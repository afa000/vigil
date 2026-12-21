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
from saved_tasks import SavedTasks, TaskError, fingerprint

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
CLIENT = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".config")) / "Vigil" / "client_secret.json"
COOKIE = "vigil_inbox"


def desktop_flow(path, callback):
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))["installed"]
        client = dict(client_id=settings["client_id"], client_secret=settings["client_secret"],
                      auth_uri="https://accounts.google.com/o/oauth2/v2/auth",
                      token_uri="https://oauth2.googleapis.com/token")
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
                    "focus_on", "focus_off", "alerts_on", "alerts_off"]
    task_id: str = Field(default="", max_length=32)
    revision: int = Field(default=0, ge=0)
    title: str = Field(default="", max_length=100)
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
        self.version = 0
        self.reset()

    def reset(self):
        if self.timer:
            self.timer.cancel()
        self.owner = self.token = self.state = ""
        self.flow = self.preview = None
        self.labels = {}
        self.account = ""
        self.expires = 0
        self.paused = False
        self.monitor = Monitor()
        self.message_ids = frozenset()
        self.version += 1

    def expire(self, deadline):
        with self.lock:
            if deadline == self.expires:
                self.reset()

    def limit(self, seconds):
        if self.timer:
            self.timer.cancel()
        self.expires = time.time() + seconds
        self.timer = Timer(seconds, self.expire, args=[self.expires])
        self.timer.daemon = True
        self.timer.start()

    def begin(self, callback, response):
        if self.token:
            raise InboxError("Disconnect the current account before signing in again.")
        flow = desktop_flow(self.path, callback)
        url, state = flow.authorization_url(access_type="online", prompt="select_account consent",
                                            include_granted_scopes="false")
        self.reset()
        self.flow, self.state = flow, state
        self.owner = secrets.token_urlsafe(32)
        self.limit(600)
        response.set_cookie(COOKIE, self.owner, httponly=True, samesite="lax", max_age=4300, path="/")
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
                scopes = grant.get("scope", [])
                if isinstance(scopes, str):
                    scopes = scopes.split()
                lifetime = min(3600, int(grant["expires_in"]) - 30)
                if set(scopes) != {SCOPE} or lifetime <= 0 or not grant["access_token"]:
                    raise ValueError
                self.token = grant["access_token"]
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
                    tasks=tasks, monitor=self.monitor.status())

    def require(self, owner):
        if not self.token or self.owner != owner or time.time() >= self.expires:
            raise InboxError("Session ended. Sign in again to check Gmail.")
        if self.paused:
            raise InboxError("Resume Gmail before checking messages.")

    def poll(self):
        with self.lock:
            m = self.monitor
            if not m.watch or self.paused or time.time() < m.next_mail:
                return
            if time.time() >= self.expires:
                self.reset()
                return
            owner = self.owner
            m.next_mail = time.time() + 300
            cmd = LiveCommand(action="compare" if self.preview["comparison"] else "check",
                              label=self.preview["label"], days=self.preview["days"], version=self.version)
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
                    if background and self.message_ids == frozenset(ids):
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
                self.preview = result
                self.message_ids = frozenset(ids)
                if background:
                    self.monitor.last_mail = time.time()
                    self.monitor.polls += 1
                    self.monitor.changes += 1
                    self.monitor.mail_note = "Selection changed. Review the refreshed proposals."
            else:
                self.labels = labels
                self.account = account
            self.version += 1
            if not background:
                return self.status()

    def configure(self, owner, action):
        m = self.monitor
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
            m.focus = time.time() + 1800 if action == "focus_on" else 0
        self.version += 1
        return self.status()

    def execute(self, cmd, request, response):
        owner = request.cookies.get(COOKIE)
        with self.lock:
            if self.expires and self.expires <= time.time():
                self.reset()
            if self.owner and owner != self.owner:
                raise InboxError("Another browser has an active session. Disconnect there first.")
            if cmd.action == "connect":
                if request.url.hostname != "127.0.0.1":
                    raise InboxError("Open Vigil at 127.0.0.1 to sign in.")
                return self.begin(str(request.base_url) + "oauth/gmail", response)
            if cmd.action == "status":
                return self.status()
            if cmd.action in ("edit", "complete", "archive", "restore", "forget", "snooze"):
                self.tasks.change(cmd)
                self.version += 1
                return self.status()
            if self.version != cmd.version:
                raise InboxError("Session changed. Refresh the inbox.")
            if cmd.action in ("monitor_start", "monitor_stop", "watch", "unwatch", "alerts_on",
                              "alerts_off", "focus_on", "focus_off"):
                return self.configure(owner, cmd.action)
            if not owner or self.owner != owner:
                raise InboxError("Session changed. Refresh the inbox.")
            if cmd.action in ("save", "dismiss"):
                self.require(owner)
                self.tasks.decide(self.account, self.preview, cmd.index,
                                  "active" if cmd.action == "save" else "dismissed")
                self.version += 1
                return self.status()
            if cmd.action == "disconnect":
                token = self.token
                self.reset()
                response.delete_cookie(COOKIE)
                return dict(self.status(), revoked=not token or revoke(token))
            if cmd.action in ("pause", "resume", "clear"):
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
