"""Loopback dashboard with isolated demo and optional Gmail preview."""
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from reminders import LEAD, open_store, utc
from live_inbox import Pilot, install
from monitor import lifespan_for
from vigil import Commitment, Context, Policy

ROOT = Path(__file__).resolve().parent
START = datetime.fromisoformat("2027-01-14T19:00-05:00")
ZONE = START.tzinfo
DURATIONS = (30, 60, 120)
# Each entry has one commitment. Only the fictional inbox contains message bodies.
INBOX = {
    "meridian": ("Meridian Labs", "Confirm interview slot", "Mia Chen", [
        ("18:48", "Please confirm your interview slot by January 14, 2027 at 7:45 PM EST.")]),
    "juniper": ("Juniper Works", "Complete coding assessment", "Noah Brooks", [
        ("17:15", "Complete your coding assessment by January 14, 2027 at 8:45 PM EST."),
        ("19:30", "Your coding assessment is now due January 14, 2027 at 10:30 PM EST.")]),
    "orbit": ("Orbit Studio", "Upload portfolio", "Lena Singh", [
        ("18:05", "Upload your portfolio by 2027-01-15 02:15 UTC.")]),
    "atlas": ("Atlas Systems", "Submit transcript", "Alex Park", [
        ("18:52", "Please submit your transcript soon. We need it before the final review.")]),
    "north": ("Northstar", "Send references", "Sam Ellis", [
        ("18:20", "Send your references by January 15, 2027 at 4 PM.")]),
    "forma": ("Forma Design", "Send availability", "Ana Perez", [
        ("16:40", "Send your availability by tomorrow at 12 PM EST.")]),
}


def local(stamp):
    return datetime.fromisoformat(stamp).astimezone(ZONE) if stamp else None


def messages():
    for key, (_, _, _, rows) in INBOX.items():
        for index, (at, body) in enumerate(rows):
            stamp = START.replace(hour=int(at[:2]), minute=int(at[3:]))
            yield stamp, key, dict(id=f"{key}-{index}", received_at=stamp.isoformat(), body=body)


MAIL = sorted(messages())
SCHEMA = """
CREATE TABLE IF NOT EXISTS demo (
    id INTEGER PRIMARY KEY CHECK (id=1), clock TEXT, synced TEXT, version INTEGER
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY, stamp TEXT, kind TEXT, title TEXT, detail TEXT, task TEXT
);
"""


def log(store, at, kind, title, detail="", task=None):
    store.db.execute("INSERT INTO activity(stamp,kind,title,detail,task) VALUES(?,?,?,?,?)",
                     (utc(at), kind, title, detail, task))


def meta(row):
    key = row["task"].split(":")[0]
    company, title, sender, _ = INBOX.get(key, ("Personal", row["title"], "You", []))
    return key, company, title, sender


def receive(store, at, key):
    # A manual correction takes precedence over a subsequent fictional message.
    current = next((row for row in store.tasks() if meta(row)[0] == key), None)
    if current and current["status"] != "open":
        return
    corrected = store.db.execute(
        "SELECT 1 FROM activity WHERE kind='correct' AND task LIKE ?", (key + ":%",)
    ).fetchone()
    company, title, _, _ = INBOX[key]
    if corrected:
        log(store, at, "mail", "New email from " + company, "Check the update against your saved time.",
            current["task"])
        return
    thread = [m for stamp, k, m in MAIL if key == k and stamp <= at]
    store.sync({"id": key, "messages": thread}, at)
    row = next(r for r in store.tasks() if meta(r)[0] == key)
    kind = "review" if not row["due"] else "update" if len(thread) > 1 else "mail"
    label = {"review": "Needs review", "update": "Deadline updated", "mail": "Reminder added"}[kind]
    log(store, at, kind, label, f"{company} · {title}", row["task"])


def seed(store, version=1):
    store.db.execute("INSERT INTO demo VALUES(1,?,?,?)", (utc(START), utc(START), version))
    for stamp, key, _ in MAIL:
        if stamp <= START:
            receive(store, stamp, key)


def run_checks(store, at):
    for task, outcome, reason in store.tick(at):
        title = meta(next(r for r in store.tasks() if r["task"] == task))[2]
        log(store, at, outcome.lower(), title, reason, task)


def advance(store, now, end, synced):
    """Visit each due instant, applying incoming messages before simultaneous checks."""
    if not store.settings()["paused"]:
        at = now
        while True:
            for stamp, key, _ in MAIL:
                if synced < stamp <= at:
                    receive(store, stamp, key)
            synced = at
            run_checks(store, at)
            if at == end:
                break
            future = [stamp for stamp, _, _ in MAIL if stamp > at]
            checks = [local(row["run_at"]) for row in store.pending()]
            at = min([end, *future, *(t for t in checks if t > at)])
    store.db.execute("UPDATE demo SET clock=?, synced=?", (utc(end), utc(synced)))


def preview(tasks, now, minutes, urgent):
    end = now + timedelta(minutes=minutes)
    result = []
    for item in tasks:
        due = item["due"]
        if not item["run_at"] or not due or due <= now or item["alerted"]:
            continue
        at = max(now, item["wake"] or (due - LEAD))
        if at >= end:
            continue
        commitment = Commitment(item["task"], item["title"], item["source"], due)
        decision, _ = Policy.evaluate(commitment, Context(at, end, urgent), already_alerted=False)
        result.append(dict(title=item["title"], time=at, due=due, decision=decision.name))
    return result


def snapshot(store):
    demo = store.db.execute("SELECT * FROM demo").fetchone()
    now, synced = local(demo["clock"]), local(demo["synced"])
    settings = store.settings()
    focus = local(settings["focus_until"])
    if focus and focus <= now:
        focus = None
    tasks = []
    alerted_keys = {tuple(row) for row in store.db.execute(
        "SELECT task,due FROM decisions WHERE outcome='ALERT'")}
    for row in store.tasks():
        key, company, title, sender = meta(row)
        due, check = local(row["due"]), local(row["run_at"])
        alerted = (row["task"], row["due"]) in alerted_keys
        revisions = store.db.execute("SELECT * FROM revisions WHERE task=? ORDER BY revision DESC",
                                     (row["task"],)).fetchall()
        snooze = store.db.execute("SELECT wake_at FROM snoozes WHERE task=?", (row["task"],)).fetchone()
        wake = local(snooze[0]) if snooze else None
        evidence = [dict(**m, sender=sender) for stamp, k, m in MAIL if key == k and stamp <= synced]
        reason = "Vigil checks one hour before the deadline."
        if row["status"] != "open":
            group, reason = "completed", "You marked this reminder done."
        elif not due or due <= now:
            group = "review"
            reason = ("Deadline passed" if due else
                      "Time zone missing" if key == "north" else "Deadline unclear")
        elif alerted:
            group, reason = "alerted", "Vigil already logged an alert for this deadline."
        elif wake and wake > now:
            group, reason = "snoozed", "You chose a later check time."
        elif focus and not settings["allow_urgent"] and check and due - LEAD <= now:
            group, reason = "held", "Focus is holding this reminder until the session ends or the deadline passes."
        else:
            group = "upcoming"
            if check and check <= now:
                reason = "Inside the one-hour reminder window. The next check runs when the demo clock advances."
        tasks.append(dict(task=row["task"], title=title, company=company, key=key, source=row["source"],
                          revision=row["revision"], due=due, run_at=check, wake=wake, group=group,
                          alerted=alerted,
                          reason=reason, messages=evidence[::-1], previous=local(revisions[1]["due"])
                          if len(revisions) > 1 and row["status"] == "open" else None))
    tasks.sort(key=lambda t: (t["due"] is None, t["due"] or now, t["title"]))
    history = [dict(r, stamp=local(r["stamp"])) for r in store.db.execute(
        "SELECT * FROM activity ORDER BY stamp DESC, id DESC")]
    previews = {m: {mode: preview(tasks, now, m, mode == "urgent") for mode in ("strict", "urgent")}
                for m in DURATIONS}
    return dict(now=now, synced=synced, version=demo["version"], tasks=tasks, history=history,
                paused=bool(settings["paused"]), focus=focus, urgent=bool(settings["allow_urgent"]),
                previews=previews)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["done", "correct", "snooze", "add", "advance", "start", "stop", "pause", "resume", "reset"]
    version: int
    task: str = Field(default="", max_length=160)
    revision: int = 0
    at: str = Field(default="", max_length=32)
    title: str = Field(default="", max_length=90)
    minutes: int = 0
    urgent: bool = False


def apply(store, cmd):
    db = store.db
    state = db.execute("SELECT * FROM demo").fetchone()
    if state["version"] != cmd.version:
        raise HTTPException(409, "Vigil changed in another tab. Check the latest details and try again.")
    now, synced = local(state["clock"]), local(state["synced"])
    action = cmd.action
    if action == "reset":
        for table in ("activity", "checks", "decisions", "revisions", "demo"):
            db.execute(f"DELETE FROM {table}")
        db.execute("UPDATE settings SET paused=0,focus_until=NULL,allow_urgent=0")
        seed(store, cmd.version + 1)
        return
    if action in ("correct", "snooze", "add"):
        try:
            at = datetime.strptime(cmd.at, "%Y-%m-%dT%H:%M").replace(tzinfo=ZONE)
        except ValueError:
            raise ValueError("Enter a date and time in EST.") from None
        if not now < at < START + timedelta(days=366):
            raise ValueError("Choose a future time within the demo year.")
    if action == "add":
        task = "manual-" + secrets.token_hex(8)
        store.add(task, cmd.title, at, now)
        log(store, now, action, "Reminder added", cmd.title.strip(), task)
    elif action in ("correct", "done", "snooze"):
        row = next((r for r in store.tasks() if r["task"] == cmd.task), None)
        if not row or row["revision"] != cmd.revision or row["status"] != "open":
            raise HTTPException(409, "This reminder changed. Check its latest revision.")
        if action == "correct":
            store.correct(cmd.task, cmd.revision, at, now)
            label = "Deadline corrected"
        elif action == "done":
            store.close_task(cmd.task, cmd.revision, completed=True)
            label = "Marked as done"
        else:
            store.snooze(cmd.task, cmd.revision, at, now)
            label = "Reminder snoozed"
        log(store, now, action, label, meta(row)[2], cmd.task)
    elif action in ("start", "stop"):
        if action == "start" and cmd.minutes not in DURATIONS:
            raise ValueError("Choose a focus duration.")
        until = now + timedelta(minutes=cmd.minutes) if action == "start" else None
        store.focus(until, allow_urgent=bool(until and cmd.urgent))
        log(store, now, action, "Focus started" if until else "Focus ended",
            ("Urgent alerts allowed" if cmd.urgent else "Strict focus") if until else "")
        advance(store, now, now, synced)
    elif action in ("pause", "resume"):
        store.pause(action == "pause")
        log(store, now, action, "Vigil paused" if action == "pause" else "Vigil resumed")
        if action == "resume":
            advance(store, now, now, synced)
    elif action == "advance":
        if cmd.minutes not in (5, 15, 30, 60, 120):
            raise ValueError("Choose a demo time step.")
        advance(store, now, now + timedelta(minutes=cmd.minutes), synced)
    db.execute("UPDATE demo SET version=version+1")


def create_app(path, static=ROOT / "dashboard" / "dist", *, pilot=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open_store(path) as store:
        store.db.executescript(SCHEMA)
        with store.transaction():
            if not store.db.execute("SELECT 1 FROM demo").fetchone():
                if store.tasks():
                    raise ValueError("Use a separate database for the dashboard demo.")
                seed(store)
    pilot = pilot or Pilot()
    app = FastAPI(openapi_url=None, lifespan=lifespan_for(pilot))
    install(app, pilot)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    token = secrets.token_urlsafe(32)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Local requests only."}, 403)
        if request.method == "POST" and request.headers.get("X-Vigil") != token:
            return JSONResponse({"detail": "Refresh the dashboard to reconnect."}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/state")
    def read():
        with open_store(path) as store, store.transaction():
            return dict(snapshot(store), token=token)

    @app.post("/api/command")
    def command(cmd: Command):
        try:
            with open_store(path) as store, store.transaction():
                apply(store, cmd)
                return dict(snapshot(store), token=token)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    if static is not None:
        app.mount("/", StaticFiles(directory=static, html=True))
    return app


if __name__ == "__main__":
    import argparse
    from tempfile import TemporaryDirectory
    import uvicorn
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--temporary", action="store_true", help="Run a disposable demo for browser tests.")
    parser.add_argument("--db", type=Path, default=ROOT / "local-data" / "dashboard-demo.sqlite")
    args = parser.parse_args()
    if not (ROOT / "dashboard" / "dist" / "index.html").is_file():
        parser.error("Build the dashboard first with npm --prefix dashboard run build")
    if args.temporary:
        with TemporaryDirectory() as folder:
            uvicorn.run(create_app(Path(folder) / "demo.db", pilot=Pilot(Path(folder) / "disabled.json")),
                        host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)
    else:
        uvicorn.run(create_app(args.db), host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)
