import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from monitor import Monitor
from saved_tasks import SavedTasks


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = SavedTasks(Path(folder.name) / "tasks.sqlite3")
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        self.notify = Mock(return_value=True)
        self.m = Monitor()

    def add(self, key, minutes, state="active", wake=None):
        def at(n):
            return None if n is None else (self.now + timedelta(minutes=n)).isoformat()
        with self.store.transaction() as db:
            db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,1)",
                       (key, "apply", "Private", state, at(minutes), at(wake)))

    def tick(self, minutes=0):
        self.m.tick(self.store, self.now + timedelta(minutes=minutes), self.notify)

    def test_quiet_focus_batch_restart_and_forget(self):
        self.add("a", 60)
        self.add("b", 40)
        self.add("c", 10)
        self.tick()
        self.m.enabled = True
        self.tick()
        self.assertEqual(self.m.ready, 3)
        self.m.desktop = True
        self.m.focus = self.now.timestamp() + 1800
        self.tick()
        self.assertEqual(self.m.held, 3)
        self.notify.assert_not_called()
        self.tick(30)
        self.assertEqual(self.m.sent, 1)
        self.m = Monitor()
        self.m.enabled = self.m.desktop = True
        self.tick(31)
        self.notify.assert_called_once_with()
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone()[0], 2)
            db.execute("DELETE FROM tasks")
            self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)

    def test_personal_reminder_alerts_at_time_once_and_respects_focus(self):
        self.add("personal", 30)
        with self.store.transaction() as db:
            db.execute("UPDATE tasks SET action='Personal reminder'")
        self.m.enabled = self.m.desktop = True
        self.tick(29)
        self.notify.assert_not_called()
        self.m.focus = self.now.timestamp() + 31 * 60
        self.tick(30)
        self.assertEqual(self.m.held, 1)
        self.notify.assert_not_called()
        self.tick(31)
        self.tick(32)
        self.notify.assert_called_once_with()

    def test_ineligible_and_uncertain_submission(self):
        self.add("a", 10, wake=5)
        self.add("b", None)
        self.add("c", 90)
        self.add("d", 10, "dismissed")
        self.add("e", 10, "done")
        self.add("f", 0)
        self.m.enabled = self.m.desktop = True
        self.notify.return_value = False
        self.tick()
        self.notify.assert_not_called()
        self.tick(5)
        self.tick(6)
        self.notify.assert_called_once_with()
        self.assertIn("unconfirmed", self.m.delivery)
        self.assertEqual(self.m.sent, 0)
        with self.store.transaction() as db:
            db.execute("UPDATE tasks SET wake=? WHERE id='a'", ((self.now+timedelta(minutes=8)).isoformat(),))
        self.tick(8)
        self.assertEqual(self.notify.call_count, 2)
