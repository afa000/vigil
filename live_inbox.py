"""One short-lived Gmail preview per local dashboard process."""
import json
import os
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock, Timer
from typing import Literal

import httpx
from fastapi import HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from pydantic import BaseModel, ConfigDict, Field

from gmail_reader import Gmail, InboxError, scan
from monitor import Monitor
from assistant_intent import Question, classify
import voice
import connection
from connection import SCOPE
from saved_tasks import SavedTasks, TaskError, fingerprint

CLIENT = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".config")) / "Vigil" / "client_secret.json"
COOKIE = "vigil_inbox"


def desktop_flow(path, callback):
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))["installed"]
        client = dict(client_id=settings["client_id"], client_secret=settings["client_secret"],
                      auth_uri="https://accounts.google.com/o/oauth2/v2/auth",
                      token_uri=connection.TOKEN_URL)
        if not client["client_id"].endswith(".apps.googleusercontent.com") or not client["client_secret"]:
            raise ValueError
        flow = Flow.from_client_config({"installed": client}, [SCOPE],
                                       redirect_uri=callback, autogenerate_code_verifier=True)
        flow.oauth2session.trust_env = False
        return flow
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise InboxError("Install a valid Google Desktop client file and try again.") from None


def revoke(token):
    try:
        return httpx.post("https://oauth2.googleapis.com/revoke", data={"token": token},
                          timeout=10, trust_env=False, follow_redirects=False).status_code == 200
    except httpx.HTTPError:
        return False


class LiveCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["status", "connect", "labels", "check", "compare", "source", "receipt", "pause",
                    "resume", "clear", "disconnect", "save", "dismiss", "edit", "complete", "restore",
                    "archive", "forget", "snooze", "watch", "unwatch", "monitor_start", "monitor_stop",
                    "focus_on", "focus_off", "alerts_on", "alerts_off", "renew", "pin", "unpin", "rate",
                    "remind"]
    feedback: Literal["now", "later", "irrelevant", "incorrect", "clear"] | None = None
    remember: bool = False
    task_id: str = Field(default="", max_length=32)
    revision: int = Field(default=0, ge=0)
    title: str = Field(default="", max_length=100)
    important: bool = False
    minutes: int | None = Field(default=None, ge=1, le=1440)
    due: str | None = Field(default=None, max_length=48)
    wake: str | None = Field(default=None, max_length=48)
    label: str = Field(default="", max_length=160)
    days: Literal[1, 7, 30] = 7
    index: int = Field(default=0, ge=0)
    version: int = 0


class Pilot:
    def __init__(self, path=CLIENT):
        self.path = path
        self.tasks = SavedTasks(path.with_name("tasks.sqlite3"))
        self.lock = RLock()
        self.timer = None
        self.vault = path.with_name("connection.dpapi")
        self.version = 0
        self.reset()
        if self.vault.exists():
            try:
                record = connection.load(self.vault)
                if record["until"] <= time.time():
                    self.vault.unlink()
                    return
                self.owner = record["owner"]
                self.record = record
                self.renew()
            except Exception:
                self.problem = "Cannot open the saved connection. Check the Windows profile or remove it locally."

    def reset(self):
        if self.timer:
            self.timer.cancel()
        self.owner = self.token = self.state = ""
        self.flow = self.preview = None
        self.labels = {}
        self.account = ""
        self.expires = 0
        self.paused = False
        self.record = None
        self.remember = False
        self.problem = ""
        self.retry = 0
        self.monitor = Monitor()
        self.message_ids = frozenset()
        self.version += 1

    def persist(self, **changes):
        record = dict(self.record, **changes)
        try:
            connection.save(self.vault, record)
        except Exception:
            raise InboxError("Cannot save settings. Check Windows storage before restarting.") from None
        self.record = record

    def renew(self):
        """Under the pilot lock. Never send a token to the browser."""
        try:
            grant = connection.renew(self.path, self.record["refresh"])
            token, lifetime = connection.access(grant, renewal=True)
            if grant.get("refresh_token"):
                self.persist(refresh=grant["refresh_token"])
        except Exception as error:
            permanent = isinstance(error, ValueError) or (
                isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (400, 401, 403))
            self.problem = ("Google access needs attention. Disconnect and sign in again." if permanent else
                            "Renewal failed. Check your connection. Vigil will retry in a minute.")
            self.retry = self.record["until"] if permanent else time.time() + 60
            return
        self.token = token
        self.problem = ""
        self.retry = 0
        self.limit(min(lifetime, self.record["until"] - time.time()))
        pin = self.record.get("pin")
        if pin and not self.monitor.enabled:
            self.monitor.enabled = True
            self.monitor.focus = pin["focus"]
            self.monitor.desktop = pin["desktop"]
            if pin.get("label"):
                self.monitor.watch = True
                self.account = pin["account"]
                self.labels = {pin["label"]: pin["name"]}
                self.monitor.mail_note = "Restoring the saved selection…"
        self.version += 1

    def maintain(self):
        with self.lock:
            if not self.record:
                return
            now = time.time()
            if now >= self.record["until"]:
                self.reset()
                self.vault.unlink(missing_ok=True)
            elif (now >= self.retry and self.expires - now <= 120 and not self.paused
                  and (not self.token or self.record["until"] - now > 120)):
                self.renew()

    def expire(self, deadline):
        with self.lock:
            if deadline == self.expires:
                if self.record and self.record["until"] > time.time():
                    self.token = ""
                    self.preview = None
                    if not self.record.get("pin"):
                        self.monitor.watch = False
                    self.message_ids = frozenset()
                    self.expires = 0
                    self.problem = self.problem or "Gmail access expired. Waiting for renewal."
                    self.version += 1
                else:
                    remove = bool(self.record)
                    self.reset()
                    if remove:
                        self.vault.unlink(missing_ok=True)

    def limit(self, seconds):
        if self.timer:
            self.timer.cancel()
        self.expires = time.time() + seconds
        self.timer = Timer(seconds, self.expire, args=[self.expires])
        self.timer.daemon = True
        self.timer.start()

    def begin(self, callback, response, remember=False):
        if self.token or self.vault.exists():
            raise InboxError("Disconnect the current account before signing in again.")
        if remember and os.name != "nt":
            raise InboxError("Remembering Gmail requires Windows.")
        flow = desktop_flow(self.path, callback)
        url, state = flow.authorization_url(access_type="offline" if remember else "online", prompt="select_account consent",
                                            include_granted_scopes="false")
        self.reset()
        self.remember = remember
        self.flow, self.state = flow, state
        self.owner = secrets.token_urlsafe(32)
        self.limit(600)
        response.set_cookie(COOKIE, self.owner, httponly=True, samesite="lax",
                            max_age=30 * 86400 if remember else 4300, path="/")
        return {"url": url}

    def finish(self, owner, state, code):
        with self.lock:
            if not self.flow or not owner or self.owner != owner or self.state != state:
                return False
            flow = self.flow
            self.flow = None
            try:
                if not code or time.time() >= self.expires:
                    raise ValueError
                grant = flow.fetch_token(code=code, timeout=15)
                self.token, lifetime = connection.access(grant)
                if self.remember:
                    if not grant.get("refresh_token"):
                        raise ValueError
                    self.record = {}
                    self.persist(refresh=grant["refresh_token"], owner=owner, until=time.time()+29*86400, pin=None)
                self.limit(lifetime)
                self.version += 1
                return True
            except Exception:
                # OAuth errors can include sensitive response fields.
                self.reset()
                return False

    def status(self):
        tasks, preview = self.tasks.snapshot(self.account, self.preview)
        return dict(configured=self.path.is_file(), connected=bool(self.token), paused=self.paused,
                    labels=self.labels, preview=preview, version=self.version, expires=self.expires,
                    tasks=tasks, monitor=self.monitor.status(), remembered=bool(self.record),
                    pinned=bool(self.record and self.record.get("pin")), problem=self.problem)

    def require(self, owner):
        if not self.token or self.owner != owner or time.time() >= self.expires:
            raise InboxError("Session ended. Sign in again to check Gmail.")
        if self.paused:
            raise InboxError("Resume Gmail before checking messages.")

    def poll(self):
        with self.lock:
            m = self.monitor
            if not m.watch or not self.token or self.paused or time.time() < m.next_mail:
                return
            if time.time() >= self.expires:
                self.expire(self.expires)
                return
            owner = self.owner
            m.next_mail = time.time() + 300
            selection = self.preview or self.record["pin"]
            cmd = LiveCommand(action="compare" if selection["comparison"] else "check",
                              label=selection["label"], days=selection["days"], version=self.version)
        try:
            self.read(owner, cmd, background=True)
        except Exception:
            with self.lock:
                if self.monitor is m and m.watch:
                    m.mail_note = ("Check interrupted. Keeping the previous preview. "
                                   "Check the selection size or try a manual refresh.")

    def read(self, owner, cmd, background=False):
        with self.lock:
            self.require(owner)
            version = self.version
            token = self.token
            if version != cmd.version:
                raise InboxError("The session changed. Refresh the inbox.")
            scanning = cmd.action in ("check", "compare")
            if scanning and cmd.label not in self.labels:
                raise InboxError("Select a custom Gmail label first.")
            if scanning and not background and self.monitor.watch:
                raise InboxError("Stop watching before running a new scan.")
            if cmd.action in ("source", "receipt"):
                rows = self.preview["groups" if cmd.action == "receipt" else "items"] if self.preview else []
                if cmd.index >= len(rows):
                    raise InboxError("Check Gmail again to refresh this item.")
                item = rows[cmd.index]
                if cmd.action == "receipt":
                    if "evidence" not in item:
                        raise InboxError("No later evidence for this task.")
                    item = item["evidence"]
                label = self.preview["label"]

        # Never hold the lock during mail requests. Pausing, clearing or disconnecting
        # invalidates an in-flight check before its next fetch or snapshot replacement.
        def check():
            with self.lock:
                self.require(owner)
                if version != self.version:
                    raise InboxError("The session changed. Check the current selection.")

        gmail = Gmail(token)
        try:
            check()
            if cmd.action == "labels":
                account = fingerprint(gmail.get("profile", fields="emailAddress")["emailAddress"].casefold())
                check()
                labels = gmail.labels()
            elif scanning:
                ids = gmail.ids(cmd.label, cmd.days)
                with self.lock:
                    check()
                    if background and self.preview is not None and self.message_ids == frozenset(ids):
                        self.monitor.last_mail = time.time()
                        self.monitor.polls += 1
                        self.monitor.mail_note = "No changes. Skipped message bodies and extraction."
                        return
                result = scan(gmail, cmd.label, cmd.days, datetime.now(timezone.utc), check,
                              compare=cmd.action == "compare", ids=ids)
            else:
                _, message = gmail.message(item["source"], label)
                quote = message["body"]
                if "line" in item:
                    quote = quote.splitlines()[item["line"]]
        finally:
            gmail.client.close()
        with self.lock:
            check()
            if cmd.action in ("source", "receipt"):
                timing = ""
                if "timingSpan" in item:
                    start, stop = item["timingSpan"]
                    timing = message["body"][start:stop][:450]
                return {"quote": quote[:450] or "No readable text. Check the message in Gmail.",
                        "timing": timing,
                        "received": message["received_at"]}
            if scanning:
                restored = self.preview is None
                self.preview = result
                self.message_ids = frozenset(ids)
                if background:
                    self.monitor.last_mail = time.time()
                    self.monitor.polls += 1
                    if restored:
                        self.monitor.mail_note = "Selection restored. New baseline ready."
                    else:
                        self.monitor.changes += 1
                        self.monitor.mail_note = "Selection changed. Review the refreshed proposals."
            else:
                self.labels = labels
                self.account = account
            self.version += 1
            if not background:
                return self.status()

    def configure(self, owner, action, minutes=None):
        m = self.monitor
        if action in ("focus_on", "focus_off"):
            if self.paused or not m.enabled:
                raise InboxError("Resume monitoring before changing focus.")
            focus = time.time() + (minutes or 30) * 60 if action == "focus_on" else 0
        if self.record and self.record.get("pin"):
            if action in ("monitor_stop", "unwatch", "alerts_off", "alerts_on", "watch"):
                self.persist(pin=None)
                if not self.preview:
                    m.watch = False
            elif action in ("focus_on", "focus_off"):
                self.persist(pin=dict(self.record["pin"], focus=focus))
        if action == "monitor_stop":
            self.monitor = Monitor()
        elif self.paused:
            raise InboxError("Resume Gmail first.")
        elif action == "watch":
            self.require(owner)
            if not self.preview or self.preview["label"] not in self.labels:
                raise InboxError("Check a selection before watching it.")
            m.enabled = m.watch = True
            m.next_mail = m.last_mail = m.polls = m.changes = 0
            m.mail_note = "Checking selection…"
        elif action == "monitor_start":
            m.enabled = True
        elif not m.enabled:
            raise InboxError("Start monitoring first.")
        elif action == "unwatch":
            m.watch = False
        elif action in ("alerts_on", "alerts_off"):
            m.desktop = action == "alerts_on" and os.name == "nt"
        elif action in ("focus_on", "focus_off"):
            m.focus = focus
        self.version += 1
        return self.status()

    def execute(self, cmd, request, response):
        owner = request.cookies.get(COOKIE)
        with self.lock:
            if self.expires and self.expires <= time.time():
                self.expire(self.expires)
            if self.owner and owner != self.owner:
                raise InboxError("Another browser has an active session. Disconnect there first.")
            if cmd.action == "connect":
                if request.url.hostname != "127.0.0.1":
                    raise InboxError("Open Vigil at 127.0.0.1 to sign in.")
                return self.begin(str(request.base_url) + "oauth/gmail", response, cmd.remember)
            if cmd.action == "status":
                return self.status()
            if cmd.action in ("edit", "complete", "archive", "restore", "forget", "snooze", "rate"):
                self.tasks.change(cmd)
                self.version += 1
                return self.status()
            if self.version != cmd.version:
                raise InboxError("Session changed. Refresh the inbox.")
            if cmd.action == "remind":
                self.tasks.remind(cmd.title, cmd.due)
                self.version += 1
                return self.status()
            if cmd.action in ("monitor_start", "monitor_stop", "watch", "unwatch", "alerts_on",
                              "alerts_off", "focus_on", "focus_off"):
                return self.configure(owner, cmd.action, cmd.minutes)
            if not owner or self.owner != owner:
                raise InboxError("Session changed. Refresh the inbox.")
            if cmd.action in ("pin", "unpin", "renew"):
                if not self.record:
                    raise InboxError("Connect with Remember Gmail first.")
                if cmd.action == "renew":
                    self.paused = False
                    self.renew()
                    return self.status()
                pin = None
                if cmd.action == "pin":
                    self.require(owner)
                    m = self.monitor
                    if not m.enabled:
                        raise InboxError("Start monitoring first.")
                    pin = dict(desktop=m.desktop, focus=m.focus)
                    if m.watch:
                        if not self.preview:
                            raise InboxError("Wait for the first check.")
                        label = self.preview["label"]
                        pin.update(label=label, name=self.labels[label], days=self.preview["days"],
                                   comparison=bool(self.preview["comparison"]), account=self.account)
                self.persist(pin=pin)
                if not pin and not self.preview:
                    self.monitor.watch = False
                self.version += 1
                return self.status()
            if cmd.action in ("save", "dismiss"):
                self.require(owner)
                self.tasks.decide(self.account, self.preview, cmd.index,
                                  "active" if cmd.action == "save" else "dismissed")
                self.version += 1
                return self.status()
            if cmd.action == "disconnect":
                token = self.record["refresh"] if self.record else self.token
                if self.record:
                    self.vault.unlink(missing_ok=True)
                self.reset()
                response.delete_cookie(COOKIE)
                return dict(self.status(), revoked=not token or revoke(token))
            if cmd.action in ("pause", "resume", "clear"):
                if self.record and self.record.get("pin") and cmd.action != "resume":
                    self.persist(pin=None)
                if cmd.action == "clear":
                    self.message_ids = frozenset()
                    self.monitor.watch = False
                    self.preview = None
                    self.labels = {}
                else:
                    self.paused = cmd.action == "pause"
                    if self.paused:
                        self.monitor = Monitor()
                self.version += 1
                return self.status()
        return self.read(owner, cmd)


def install(app, pilot):
    @app.post("/api/voice/{operation}")
    async def speech(operation: str, request: Request):
        if pilot.owner and request.cookies.get(COOKIE) != pilot.owner:
            raise HTTPException(403, "Use the browser connected to Vigil.")
        return await voice.process(request, operation)

    @app.post("/api/ask")
    def ask(query: Question, request: Request):
        with pilot.lock:
            if pilot.owner and request.cookies.get(COOKIE) != pilot.owner:
                raise HTTPException(403, "Use the browser connected to Vigil.")
        return classify(query)

    @app.post("/api/inbox")
    def inbox(cmd: LiveCommand, request: Request, response: Response):
        try:
            return pilot.execute(cmd, request, response)
        except InboxError as error:
            raise HTTPException(400, str(error)) from None
        except TaskError as error:
            raise HTTPException(409, str(error)) from None
        except Exception:
            raise HTTPException(502, "Gmail check failed. The last successful preview is unchanged.") from None

    @app.get("/oauth/gmail")
    def callback(request: Request):
        params = request.query_params
        ok = pilot.finish(request.cookies.get(COOKIE), params.get("state"), params.get("code"))
        return RedirectResponse("/#inbox" if ok else "/#inbox-denied", status_code=303,
                                headers={"Referrer-Policy": "no-referrer"})
