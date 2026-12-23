"""Server-side checks. Only fixed, non-private text can reach Windows."""
import os
import subprocess
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread

from vigil import Commitment, Context, Decision, Policy
from saved_tasks import REMINDER


def notify_windows():
    if os.name != "nt":
        return False
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    # The script has no user, model or mailbox inputs, including in the command line.
    script = """
$ErrorActionPreference='Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null
$n=[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Vigil')
$xml=New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text>Vigil</text><text>A saved task is due within an hour. Check your local dashboard.</text></binding></visual></toast>')
$toast=[Windows.UI.Notifications.ToastNotification]::new($xml)
$toast.Tag='vigil-deadline'
$toast.ExpirationTime=[DateTimeOffset]::Now.AddMinutes(5)
$n.Show($toast)
"""
    try:
        result = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command", script],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def evaluate(row, now, focus):
    if row["state"] != "active" or (row["wake"] and datetime.fromisoformat(row["wake"]) > now):
        return None
    due = datetime.fromisoformat(row["due"]) if row["due"] else None
    if row["action"] == REMINDER:
        if not due or due > now:
            return None
        return Decision.HOLD if focus else Decision.ALERT
    task = Commitment(row["id"], row["action"], "saved", due)
    if focus and due and due - now > Context(now).lead:
        return Decision.DIGEST
    return Policy.evaluate(task, Context(now, focus_until=focus), already_alerted=False)[0]


class Monitor:
    def __init__(self):
        self.enabled = self.desktop = self.watch = False
        self.focus = self.next_mail = self.last_mail = self.checked = 0
        self.polls = self.changes = self.sent = self.held = self.ready = 0
        self.mail_note = self.delivery = ""
        self.error = ""

    def status(self):
        return dict(vars(self), windows=os.name == "nt")

    def tick(self, store, now, notify=notify_windows):
        """Called under the pilot lock. Edits and pause cannot race a delivery."""
        if not self.enabled:
            return
        self.checked = now.timestamp()
        focus = datetime.fromtimestamp(self.focus, timezone.utc) if self.focus > self.checked else None
        self.held = self.ready = 0
        if not store.path.exists():
            return
        claimed = []
        with store.transaction() as db:
            for row in db.execute("SELECT * FROM tasks WHERE state='active'").fetchall():
                decision = evaluate(row, now, focus)
                if decision not in (Decision.ALERT, Decision.HOLD):
                    continue
                key = (row["id"], row["due"], row["wake"] or "")
                if db.execute("SELECT 1 FROM attempts WHERE task=? AND due=? AND wake=?", key).fetchone():
                    continue
                if decision == Decision.HOLD:
                    self.held += 1
                    continue
                self.ready += 1
                if self.desktop:
                    db.execute("INSERT INTO attempts VALUES(?,?,?,'pending')", key)
                    claimed.append(key)
        if not claimed:
            return
        # Reserve before the OS call. A crash could lose an alert, but replaying an
        # uncertain submission could interrupt the user twice. Batch simultaneous alerts.
        ok = notify()
        self.ready = 0
        self.sent += int(ok)
        self.delivery = ("Submitted to Windows" if ok else "Delivery unconfirmed. Check saved tasks.")
        with store.transaction() as db:
            db.executemany("UPDATE attempts SET outcome=? WHERE task=? AND due=? AND wake=?",
                           [(("submitted" if ok else "uncertain"), *key) for key in claimed])


def lifespan_for(pilot):
    @asynccontextmanager
    async def lifespan(_app):
        stop = Event()

        def run(mail):
            while not stop.wait(3 if mail else 5):
                try:
                    if mail:
                        pilot.maintain()
                        pilot.poll()
                    else:
                        with pilot.lock:
                            if not stop.is_set() and not pilot.paused:
                                if pilot.expires and pilot.expires <= time.time():
                                    pilot.expire(pilot.expires)
                                pilot.monitor.tick(pilot.tasks, datetime.now(timezone.utc))
                except Exception:
                    with pilot.lock:
                        pilot.monitor.error = "Background check failed. Review the dashboard."

        workers = [Thread(target=run, args=(mail,), daemon=True) for mail in (True, False)]
        for worker in workers:
            worker.start()
        try:
            yield
        finally:
            stop.set()
            with pilot.lock:
                pilot.reset()
            for worker in workers:
                worker.join(timeout=1)

    return lifespan
