import json
import unittest
from dataclasses import replace
from datetime import datetime

from benchmark import FIXTURES, compare, evaluate, load
from inbox import commitments, deadline, extract
from replay import replay


class InboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.threads = load("inbox.jsonl")
        cls.scenarios = load("replay.jsonl")

    def test_quoted_old_request_is_ignored(self):
        event, = extract(self.threads["t06"])
        self.assertEqual(event.due.isoformat(), "2027-01-15T02:00:00+00:00")
        self.assertNotIn(">", event.quote)

    def test_no_action_for_optional_receipt_or_embedded_command(self):
        for key in ("t02", "t03", "t12"):
            with self.subTest(key=key):
                self.assertEqual(extract(self.threads[key]), [])

    def test_no_guess_for_missing_or_invalid_time(self):
        for key in ("t05", "t11"):
            event, = extract(self.threads[key])
            self.assertIsNone(event.due)
        for text in ("by February 30, 2027 at 2 PM EST", "by January 3, 2027 at 0 AM UTC",
                     "by April 4, 2027 at 3 PM UTC or by April 5, 2027 at 4 PM UTC"):
            self.assertIsNone(deadline(text))

    def test_noon_and_midnight(self):
        self.assertEqual(deadline("by May 1, 2027 at 12 PM UTC").hour, 12)
        self.assertEqual(deadline("by May 1, 2027 at 12 AM UTC").hour, 0)

    def test_two_actions_and_duplicate_delivery(self):
        self.assertEqual(len(extract(self.threads["t09"])), 1)
        events = extract(self.threads["t10"])
        self.assertEqual([e.action for e in events], ["confirm interview", "upload portfolio"])

    def test_extension_replaces_old_deadline_only_after_receipt(self):
        thread = self.threads["t07"]
        reversed_mail = {**thread, "messages": thread["messages"][::-1]}
        steps = list(replay(reversed_mail, self.scenarios["t07"]))
        self.assertEqual([s["source"] for s in steps], ["m07a", "m07b", "m07b", "m07b"])
        self.assertEqual([s["actual"] for s in steps], ["HOLD", "HOLD", "DIGEST", "ALERT"])
        self.assertIn("19:45 -0500", steps[0]["reason"])
        self.assertIn("22:30 -0500", steps[-1]["reason"])

    def test_cancellation(self):
        thread = self.threads["t08"]
        self.assertEqual(len(commitments(thread, datetime.fromisoformat("2027-01-14T10:59-05:00"))), 1)
        self.assertEqual(commitments(thread, datetime.fromisoformat("2027-01-14T11:00-05:00")), [])

    def test_replay_mismatches(self):
        differences = [(key, s["expected"], s["actual"])
                       for key, scenario in self.scenarios.items()
                       for s in replay(self.threads[key], scenario)
                       if s["actual"] != s["expected"]]
        self.assertEqual(differences, [("t04", "ALERT", "ABSENT"), ("t10", "ALERT", "REVIEW")])


class BenchmarkTests(unittest.TestCase):
    def test_matches_once_and_reports_wrong_evidence(self):
        event, = extract(load("inbox.jsonl")["t01"])
        wrong = replace(event, quote="wrong")
        rows = compare([event], [wrong, event])
        self.assertEqual([r[2] for r in rows], [[], ["extra event"]])
        self.assertEqual(compare([event], [wrong])[0][2], ["wrong evidence"])

    def test_unsupported_timestamp(self):
        event, = extract(load("inbox.jsonl")["t05"])
        guess = replace(event, due=datetime.fromisoformat("2027-01-14T11:00-05:00"))
        self.assertEqual(compare([event], [guess])[0][2], ["unsupported time"])

    def test_missed_tasks_stay_in_deadline_denominator(self):
        def empty(thread):
            self.assertEqual(set(thread), {"id", "messages"})
            return []

        counts = evaluate(empty)["counts"]
        self.assertEqual((counts["correct_times"], counts["explicit_times"]), (0, 9))
        self.assertEqual(counts["expected_tasks"], 10)

    def test_reproduce_saved_predictions(self):
        baseline = json.loads((FIXTURES / "baseline.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(evaluate(), baseline)


if __name__ == "__main__":
    unittest.main()
