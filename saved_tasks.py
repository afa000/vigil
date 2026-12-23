"""Explicit local decisions only. Never persist a Gmail payload or account address."""
import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from uuid import uuid4

REMINDER = "Personal reminder"


class TaskError(ValueError):
    pass


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def instant(value):
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.utcoffset() is None:
            raise ValueError
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        raise TaskError("Choose a valid time with a time zone.") from None


def keys(account, preview, group):
    return {fingerprint(account, preview["items"][i]["source"], group["action"])
            for i in group["indices"]}


class SavedTasks:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=4)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, action TEXT NOT NULL, title TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('active','done','dismissed')),
                due TEXT, wake TEXT, revision INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS planning (
                task TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
                important INTEGER NOT NULL CHECK(important IN (0,1)),
                minutes INTEGER CHECK(minutes BETWEEN 1 AND 1440))""")
            db.execute("""CREATE TABLE IF NOT EXISTS feedback (
                task TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
                rating TEXT NOT NULL CHECK(rating IN ('now','later','irrelevant','incorrect')),
                rated_at TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS links (
                fingerprint TEXT PRIMARY KEY, task TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE)""")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                task TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                due TEXT NOT NULL, wake TEXT NOT NULL, outcome TEXT NOT NULL,
                PRIMARY KEY(task,due,wake))""")
            yield db

    def snapshot(self, account, preview):
        if not self.path.exists():
            return [], preview
        with self.transaction() as db:
            tasks = [dict(row, important=bool(row["important"])) for row in db.execute(
                """SELECT t.*, p.important, p.minutes, f.rating AS feedback, f.rated_at FROM tasks t
                   LEFT JOIN planning p ON t.id=p.task
                   LEFT JOIN feedback f ON t.id=f.task
                   ORDER BY state, due IS NULL, due, t.rowid""")]
            if preview and account:
                links = dict(db.execute("SELECT fingerprint,task FROM links"))
                groups = []
                for group in preview["groups"]:
                    matches = {links.get(key) for key in keys(account, preview, group)}
                    groups.append(dict(group, saved=sorted(matches - {None}),
                                       partial=len(matches) > 1))
                preview = dict(preview, groups=groups)
            return tasks, preview

    def decide(self, account, preview, index, action):
        if not account or not preview or index >= len(preview["groups"]):
            raise TaskError("Refresh the proposal before saving.")
        group = preview["groups"][index]
        row = preview["items"][group["indices"][-1]]
        uid = uuid4().hex
        try:
            with self.transaction() as db:
                db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,NULL,1)",
                           (uid, group["action"], group["action"], action, instant(row["due"])))
                db.executemany("INSERT INTO links VALUES(?,?)",
                               [(key, uid) for key in keys(account, preview, group)])
        except sqlite3.IntegrityError:
            raise TaskError("A matching decision exists. Refresh to review it.") from None

    def remind(self, title, due):
        title = title.strip()
        due = instant(due)
        if not title or not due or datetime.fromisoformat(due) <= datetime.now(timezone.utc):
            raise TaskError("Choose a title and a future reminder time.")
        with self.transaction() as db:
            if db.execute("SELECT 1 FROM tasks WHERE action=? AND title=? COLLATE NOCASE "
                          "AND due=? AND state='active'", (REMINDER, title, due)).fetchone():
                raise TaskError("This reminder already exists. Refresh to check your tasks.")
            db.execute("INSERT INTO tasks VALUES(?,?,?,'active',?,NULL,1)",
                       (uuid4().hex, REMINDER, title, due))

    def change(self, cmd):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=? AND revision=?",
                             (cmd.task_id, cmd.revision)).fetchone()
            if not row:
                raise TaskError("This task changed. Refresh before editing it.")
            if cmd.action == "rate":
                if cmd.feedback == "clear":
                    db.execute("DELETE FROM feedback WHERE task=?", (cmd.task_id,))
                elif cmd.feedback:
                    db.execute("""INSERT INTO feedback VALUES(?,?,?)
                        ON CONFLICT(task) DO UPDATE SET rating=excluded.rating, rated_at=excluded.rated_at""",
                               (cmd.task_id, cmd.feedback, datetime.now(timezone.utc).isoformat()))
                else:
                    raise TaskError("Choose a rating or clear the previous one.")
                db.execute("UPDATE tasks SET revision=revision+1 WHERE id=?", (cmd.task_id,))
                return
            if cmd.action == "forget":
                db.execute("DELETE FROM tasks WHERE id=?", (cmd.task_id,))
                return
            title, due, state, wake = row["title"], row["due"], row["state"], row["wake"]
            if cmd.action == "edit":
                title = cmd.title.strip()
                if not title:
                    raise TaskError("Enter a task title.")
                if "due" in cmd.model_fields_set:
                    due = instant(cmd.due)
                if due != row["due"]:
                    wake = None
                if {"important", "minutes"} & cmd.model_fields_set:
                    db.execute("""INSERT INTO planning VALUES(?,?,?)
                        ON CONFLICT(task) DO UPDATE SET
                        important=CASE WHEN ? THEN excluded.important ELSE important END,
                        minutes=CASE WHEN ? THEN excluded.minutes ELSE minutes END""",
                               (cmd.task_id, cmd.important, cmd.minutes,
                                "important" in cmd.model_fields_set, "minutes" in cmd.model_fields_set))
            elif cmd.action == "snooze":
                wake = instant(cmd.wake)
                if state != "active" or not wake or datetime.fromisoformat(wake) <= datetime.now(timezone.utc):
                    raise TaskError("Choose a future time for an active task.")
                if due and datetime.fromisoformat(wake) >= datetime.fromisoformat(due):
                    raise TaskError("Choose a time before the deadline or correct the deadline first.")
            else:
                state = {"complete": "done", "restore": "active", "archive": "dismissed"}[cmd.action]
                wake = None
            db.execute("UPDATE tasks SET title=?, due=?, state=?, wake=?, revision=revision+1 WHERE id=?",
                       (title, due, state, wake, cmd.task_id))
