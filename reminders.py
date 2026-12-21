"""Durable, single-account reminder checks. The local decision log is the output."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from inbox import extract
from vigil import Commitment, Context, Decision, Policy

LEAD = timedelta(hours=1)

SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions (
    task TEXT NOT NULL,
    revision INTEGER NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    received TEXT NOT NULL,
    due TEXT,
    status TEXT NOT NULL CHECK(status IN ('open', 'withdrawn', 'completed', 'canceled')),
    PRIMARY KEY (task, revision)
);
CREATE INDEX IF NOT EXISTS by_source ON revisions(task, source);
CREATE VIEW IF NOT EXISTS current_tasks AS
    SELECT * FROM revisions r WHERE revision = (
        SELECT max(revision) FROM revisions WHERE task = r.task
    );
CREATE TABLE IF NOT EXISTS checks (
    task TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    run_at TEXT NOT NULL,
    FOREIGN KEY (task, revision) REFERENCES revisions(task, revision)
);
CREATE INDEX IF NOT EXISTS by_time ON checks(run_at);
CREATE TABLE IF NOT EXISTS snoozes (
    task TEXT PRIMARY KEY REFERENCES checks(task) ON DELETE CASCADE,
    wake_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    task TEXT NOT NULL,
    revision INTEGER NOT NULL,
    due TEXT,
    evaluated_at TEXT NOT NULL,
    outcome TEXT NOT NULL,
    reason TEXT NOT NULL,
    FOREIGN KEY (task, revision) REFERENCES revisions(task, revision)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_alert ON decisions(task, due) WHERE outcome = 'ALERT';
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    focus_until TEXT,
    allow_urgent INTEGER NOT NULL DEFAULT 0,
    paused INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO settings(id) VALUES(1);
"""


def utc(value: datetime) -> str:
    """Use a fixed UTC representation so SQLite text ordering is chronological."""
    if value.utcoffset() is None:
        raise ValueError("A timestamp needs an explicit UTC offset")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


@contextmanager
def open_store(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        db.commit()
        yield Reminders(db)
    finally:
        db.close()


class Reminders:
    def __init__(self, db):
        self.db = db

    @contextmanager
    def transaction(self):
        # Reserve the writer before reading. A crash releases the lock and rolls
        # back the decision and check together. No network I/O inside this block.
        if self.db.in_transaction:
            yield
            return
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    def _latest(self, task):
        return self.db.execute("SELECT * FROM current_tasks WHERE task = ?", (task,)).fetchone()

    def _revise(self, task, revision, title, source, received, due, status, now):
        self.db.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?,?)",
                        (task, revision, title, source, received, due, status))
        self.db.execute("DELETE FROM checks WHERE task = ?", (task,))
        if status == "open":
            when = datetime.fromisoformat(due) - LEAD if due else now
            self.db.execute("INSERT INTO checks VALUES (?,?,?)", (task, revision, utc(when)))

    def sync(self, thread, now):
        """Apply a complete fictional thread through now. Ignore old snapshots."""
        cutoff = utc(now)
        received = {}
        unique = {}
        for message in thread["messages"]:
            source = message["id"]
            stamp = utc(datetime.fromisoformat(message["received_at"]))
            if stamp <= cutoff and (source not in received or stamp < received[source]):
                received[source] = stamp
                unique[source] = message
        # For tied timestamps, use the message ID as a stable secondary order.
        messages = sorted(unique.values(), key=lambda m: (received[m["id"]], m["id"]))
        events = extract({"messages": messages})
        with self.transaction():
            for event in events:
                task = f"{thread['id']}:{event.action}"
                stamp = received[event.source]
                old = self._latest(task)
                if old and (old["status"] in ("completed", "canceled") or
                            (stamp, event.source) <= (old["received"], old["source"])):
                    continue
                # A retry can have a fresh receipt time but the same source ID.
                if self.db.execute("SELECT 1 FROM revisions WHERE task = ? AND source = ?",
                                   (task, event.source)).fetchone():
                    continue
                revision = old["revision"] + 1 if old else 1
                status = "withdrawn" if event.change == "cancel" else "open"
                self._revise(task, revision, event.action, event.source, stamp,
                             utc(event.due) if event.due else None, status, now)

    def _editable(self, task, revision):
        row = self._latest(task)
        if not row or row["revision"] != revision or row["status"] != "open":
            raise ValueError("Missing, closed or stale task. Check the current revision.")
        return row

    def correct(self, task, revision, due, now):
        with self.transaction():
            row = self._editable(task, revision)
            if due <= now or utc(due) == row["due"]:
                raise ValueError("Choose a different deadline after the current time.")
            self._revise(task, revision + 1, row["title"], row["source"], row["received"],
                         utc(due), "open", now)

    def add(self, task, title, due, now):
        with self.transaction():
            if not title.strip() or due <= now or self._latest(task):
                raise ValueError("Enter a title and a future deadline.")
            self._revise(task, 1, title.strip(), task, utc(now), utc(due), "open", now)

    def snooze(self, task, revision, wake, now):
        with self.transaction():
            row = self._editable(task, revision)
            check = self.db.execute("SELECT run_at FROM checks WHERE task=?", (task,)).fetchone()
            if (not row["due"] or not check or
                    not max(utc(now), check["run_at"]) < utc(wake) < row["due"]):
                raise ValueError("Choose a time after the next check and before the deadline.")
            self.db.execute("INSERT OR REPLACE INTO snoozes VALUES (?,?)", (task, utc(wake)))
            self.db.execute("UPDATE checks SET run_at=? WHERE task=?", (utc(wake), task))

    def close_task(self, task, revision, *, completed=False):
        with self.transaction():
            row = self._editable(task, revision)
            status = "completed" if completed else "canceled"
            self._revise(task, revision + 1, row["title"], row["source"], row["received"],
                         row["due"], status, None)

    def focus(self, until, *, allow_urgent=False):
        with self.transaction():
            self.db.execute("UPDATE settings SET focus_until = ?, allow_urgent = ?",
                            (utc(until) if until else None, allow_urgent))
            # Reconsider held checks when focus ends early or urgency is enabled.
            for row in self.pending():
                if row["due"]:
                    start = datetime.fromisoformat(row["due"]) - LEAD
                    # A focus change may release a hold, but never shorten a snooze.
                    self.db.execute("""UPDATE checks SET run_at = max(?, coalesce(
                        (SELECT wake_at FROM snoozes WHERE task=checks.task), '')) WHERE task=?""",
                                    (utc(start), row["task"]))

    def pause(self, paused=True):
        with self.transaction():
            self.db.execute("UPDATE settings SET paused = ?", (paused,))

    def pending(self):
        return self.db.execute("""
            SELECT r.*, c.run_at FROM checks c JOIN current_tasks r USING(task, revision)
            WHERE status = 'open' ORDER BY run_at, task
        """).fetchall()

    def history(self):
        return self.db.execute("SELECT * FROM decisions ORDER BY id").fetchall()

    def settings(self):
        return self.db.execute("SELECT * FROM settings").fetchone()

    def tasks(self):
        return self.db.execute("""
            SELECT r.*, c.run_at FROM current_tasks r LEFT JOIN checks c USING(task, revision)
            ORDER BY task
        """).fetchall()

    def tick(self, now):
        """Commit all due local decisions before returning anything for display."""
        stamp = utc(now)
        results = []
        with self.transaction():
            settings = self.settings()
            if settings["paused"]:
                return []
            end = settings["focus_until"]
            ctx = Context(now, datetime.fromisoformat(end) if end else None,
                          bool(settings["allow_urgent"]), LEAD)
            due_rows = self.db.execute("""
                SELECT r.* FROM checks c JOIN current_tasks r USING(task, revision)
                WHERE c.run_at <= ? AND r.status = 'open' ORDER BY c.run_at, c.task
            """, (stamp,)).fetchall()
            for row in due_rows:
                results.append(self._check(row, ctx, stamp))
        return results

    def _check(self, row, ctx, stamp):
        key = row["task"]
        due = datetime.fromisoformat(row["due"]) if row["due"] else None
        item = Commitment(key, row["title"], row["source"], due)
        prior = self.db.execute("""
            SELECT 1 FROM decisions WHERE task = ? AND due = ? AND outcome = 'ALERT'
        """, (key, row["due"])).fetchone()
        outcome, reason = Policy.evaluate(item, ctx, already_alerted=prior is not None)
        if outcome == Decision.HOLD:
            # A due check is already inside its reminder window. Recheck at
            # focus end or move it to review when the deadline expires first.
            retry = min(ctx.focus_until, due)
            self.db.execute("UPDATE checks SET run_at = ? WHERE task = ?", (utc(retry), key))
        else:
            self.db.execute("DELETE FROM checks WHERE task = ?", (key,))
        self.db.execute("""
            INSERT INTO decisions(task, revision, due, evaluated_at, outcome, reason)
            VALUES (?,?,?,?,?,?)
        """, (key, row["revision"], row["due"], stamp, outcome.name, reason))
        return key, outcome.name, reason
