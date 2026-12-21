import unittest
from dataclasses import replace
from datetime import datetime, timedelta

from vigil import Commitment, Context, Decision, Policy


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()
        self.now = datetime.fromisoformat("2027-01-14T19:00:00-05:00")
        self.focus = Context(self.now, self.now + timedelta(hours=2))
        self.item = Commitment("a", "Assessment", "m1", self.now + timedelta(hours=1))

    def action(self, item, ctx):
        return self.policy.decide(item, ctx)[0]

    def test_focus_blocks_urgent_by_default(self):
        self.assertEqual(self.action(self.item, self.focus), Decision.HOLD)
        allowed = replace(self.focus, allow_urgent=True)
        self.assertEqual(self.action(self.item, allowed), Decision.ALERT)

    def test_recheck_inside_focus(self):
        item = replace(self.item, due=self.now + timedelta(minutes=90))
        allowed = replace(self.focus, allow_urgent=True)
        result, reason = self.policy.decide(item, allowed)
        self.assertEqual(result, Decision.HOLD)
        self.assertIn("19:30", reason)
        later = replace(allowed, now=self.now + timedelta(minutes=30))
        self.assertEqual(self.action(item, later), Decision.ALERT)

    def test_deadline_extension_at_focus_end(self):
        extended = replace(self.item, due=self.now + timedelta(hours=4), source="m2")
        self.assertEqual(self.action(extended, self.focus), Decision.HOLD)
        ended = replace(self.focus, now=self.focus.focus_until)
        self.assertEqual(self.action(extended, ended), Decision.DIGEST)

    def test_duplicate_source_and_changed_deadline(self):
        ctx = Context(self.now)
        self.assertEqual(self.action(self.item, ctx), Decision.ALERT)
        duplicate = replace(self.item, source="m3")
        self.assertEqual(self.action(duplicate, ctx), Decision.SILENT)
        earlier = replace(self.item, due=self.now + timedelta(minutes=20))
        self.assertEqual(self.action(earlier, ctx), Decision.ALERT)

    def test_completed_has_priority(self):
        item = replace(self.item, done=True, due=None)
        self.assertEqual(self.action(item, self.focus), Decision.SILENT)

    def test_missing_or_elapsed_time_goes_to_review(self):
        for due in (None, self.now, self.now - timedelta(seconds=1)):
            with self.subTest(due=due):
                item = replace(self.item, due=due)
                self.assertEqual(self.action(item, Context(self.now)), Decision.REVIEW)


if __name__ == "__main__":
    unittest.main()
