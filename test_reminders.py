import io
import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import Mock

from benchmark import load
from reminders import open_store
from worker import run

ROOT = Path(__file__).resolve().parent


def at(time):
    return datetime.fromisoformat(f"2027-01-14T{time}:00-05:00")


class ReminderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mail = load("inbox.jsonl")

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.sqlite"

    def cli(self, *args):
        return subprocess.check_output(
            [sys.executable, str(ROOT / "worker.py"), "--db", str(self.path), *args],
            text=True, timeout=15,
        )

    def test_extend_restart_twice_and_cancel_in_separate_processes(self):
        self.cli("sync", "t07", "--at", at("19:00").isoformat())
        self.cli("sync", "t07", "--at", at("19:30").isoformat())
        for _ in range(2):
            self.assertEqual(self.cli("tick", "--at", at("19:45").isoformat()), "")
            with open_store(self.path) as store:
                row, = store.pending()
                self.assertEqual(row["revision"], 2)
                self.assertEqual(datetime.fromisoformat(row["run_at"]), at("21:30"))
        self.cli("cancel", "t07:complete assessment", "2")
        self.cli("sync", "t07", "--at", at("21:30").isoformat())
        self.assertEqual(self.cli("tick", "--at", at("21:30").isoformat()), "")
        with open_store(self.path) as store:
            self.assertEqual(store.history(), [])
            self.assertEqual(store.pending(), [])

    def test_replay_old_snapshot_and_reject_stale_cancel(self):
        with open_store(self.path) as store:
            store.sync(self.mail["t07"], at("19:30"))
            store.sync(self.mail["t07"], at("19:00"))
            with self.assertRaises(ValueError):
                store.close_task("t07:complete assessment", 1)
            self.assertEqual(store.tick(at("19:45")), [])
            self.assertEqual(store.tick(at("21:30"))[0][1], "ALERT")
        with open_store(self.path) as store:
            store.sync(self.mail["t07"], at("21:31"))
            self.assertEqual(store.tick(at("21:31")), [])
            self.assertEqual(len(store.history()), 1)

    def test_redelivery_with_later_receipt_cannot_revert_extension(self):
        original, extension = self.mail["t07"]["messages"]
        redelivery = dict(original, received_at=at("19:40").isoformat())
        with open_store(self.path) as store:
            store.sync(self.mail["t07"], at("19:30"))
            store.sync({"id": "t07", "messages": [extension, redelivery]}, at("19:40"))
            self.assertEqual(store.tick(at("19:45")), [])
            current, = store.pending()
            self.assertEqual(current["source"], "m07b")
            self.assertEqual(current["revision"], 2)

    def test_withdrawal_and_completion(self):
        with open_store(self.path) as store:
            store.sync(self.mail["t08"], at("10:00"))
            store.sync(self.mail["t09"], at("10:00"))
            self.assertEqual(len(store.pending()), 2)
            store.sync(self.mail["t08"], at("11:00"))
            row, = store.pending()
            store.close_task(row["task"], row["revision"], completed=True)
            store.sync(self.mail["t09"], at("18:05"))
            self.assertEqual(store.tick(at("18:05")), [])
            self.assertEqual(store.pending(), [])

    def test_same_deadline_new_message_suppressed(self):
        original = self.mail["t01"]
        copy = dict(original["messages"][0], id="reminder", received_at=at("20:02").isoformat())
        with open_store(self.path) as store:
            store.sync(original, at("19:45"))
            self.assertEqual(store.tick(at("19:45"))[0][1], "ALERT")
        with open_store(self.path) as store:
            store.sync(dict(original, messages=[*original["messages"], copy]), at("20:02"))
            self.assertEqual(store.tick(at("20:02"))[0][1], "SILENT")
            self.assertEqual(len([r for r in store.history() if r["outcome"] == "ALERT"]), 1)

    def test_focus_end_rechecks_once(self):
        with open_store(self.path) as store:
            store.focus(at("20:00"))
            store.sync(self.mail["t01"], at("19:00"))
        with open_store(self.path) as store:
            self.assertEqual(store.tick(at("19:45"))[0][1], "HOLD")
            self.assertEqual(store.tick(at("19:59")), [])
            self.assertEqual(store.tick(at("20:00"))[0][1], "ALERT")
            self.assertEqual(store.tick(at("20:01")), [])

    def test_focus_change_releases_held_check(self):
        with open_store(self.path) as store:
            store.focus(at("21:00"))
            store.sync(self.mail["t01"], at("19:00"))
            store.tick(at("19:45"))
            store.focus(at("21:00"), allow_urgent=True)
            self.assertEqual(store.tick(at("19:50"))[0][1], "ALERT")

    def test_pause_and_expired_or_uncertain_go_to_review(self):
        with open_store(self.path) as store:
            store.pause()
            store.sync(self.mail["t01"], at("19:00"))
            store.sync(self.mail["t05"], at("19:00"))
        with open_store(self.path) as store:
            self.assertEqual(store.tick(at("19:45")), [])
            store.pause(False)
            self.assertEqual([r[1] for r in store.tick(at("20:45"))], ["REVIEW", "REVIEW"])
            self.assertEqual(store.pending(), [])

    def test_rollback_during_revision_keeps_prior_check(self):
        with open_store(self.path) as store:
            store.sync(self.mail["t07"], at("19:00"))
            store.db.execute("""
                CREATE TEMP TRIGGER fail_check BEFORE INSERT ON checks
                BEGIN SELECT RAISE(ABORT, 'injected failure'); END
            """)
            with self.assertRaises(sqlite3.IntegrityError):
                store.sync(self.mail["t07"], at("19:30"))
            old, = store.pending()
            self.assertEqual(old["revision"], 1)
            self.assertEqual(datetime.fromisoformat(old["run_at"]), at("19:45"))

    def test_worker_crash_before_commit_retries_on_restart(self):
        with open_store(self.path) as store:
            store.sync(self.mail["t01"], at("19:00"))
        # Stop only this isolated child between consuming the check and committing.
        child = """
import os, sys
from datetime import datetime
from reminders import open_store
with open_store(sys.argv[1]) as store:
    store.db.create_function('interrupt_worker', 0, lambda: os._exit(42))
    store.db.execute('''CREATE TEMP TRIGGER crash AFTER INSERT ON decisions
                        BEGIN SELECT interrupt_worker(); END''')
    store.tick(datetime.fromisoformat(sys.argv[2]))
"""
        stopped = subprocess.run([sys.executable, "-c", child, str(self.path), at("19:45").isoformat()],
                                 cwd=ROOT, timeout=15)
        self.assertEqual(stopped.returncode, 42)
        with open_store(self.path) as store:
            self.assertEqual(len(store.pending()), 1)
            self.assertEqual(store.history(), [])
            self.assertEqual(store.tick(at("19:46"))[0][1], "ALERT")
            self.assertEqual(store.tick(at("19:47")), [])

    def test_two_workers_one_alert(self):
        with open_store(self.path) as store:
            store.sync(self.mail["t01"], at("19:00"))
        start = Barrier(2, timeout=10)

        def compete():
            with open_store(self.path) as store:
                start.wait()
                return store.tick(at("19:45"))

        with ThreadPoolExecutor(max_workers=2) as pool:
            workers = [pool.submit(compete) for _ in range(2)]
            self.assertEqual(sum(len(job.result()) for job in workers), 1)
        with open_store(self.path) as store:
            self.assertEqual([row["outcome"] for row in store.history()], ["ALERT"])

    def test_poll_loop_with_injected_clock(self):
        with open_store(self.path) as store:
            store.sync(self.mail["t01"], at("19:00"))
            clock = Mock(side_effect=[at("19:44"), at("19:45"), at("19:46")])
            sleep = Mock(side_effect=[None, None, KeyboardInterrupt])
            output = io.StringIO()
            with redirect_stdout(output), self.assertRaises(KeyboardInterrupt):
                run(store, interval=60, now=clock, sleep=sleep)
            self.assertEqual(output.getvalue().count("ALERT"), 1)

    def test_no_naive_clock(self):
        with open_store(self.path) as store:
            with self.assertRaises(ValueError):
                store.tick(datetime(2027, 1, 14))


if __name__ == "__main__":
    unittest.main()
