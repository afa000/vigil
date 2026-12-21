"""Fictional cross-thread reconciliation cases. No account or model required."""
import json
import unittest

from reconciliation import reconcile


def message(mid, day, body, domain="recruit.example"):
    return dict(id=mid, body=body, domain=domain, received_at=f"2027-03-{day:02}T12:00:00+00:00")


def task(mid, action="Complete assessment", method="model", due=None):
    return dict(source=mid, action=action, line=0, method=method, due=due, outcome="REVIEW")


class ReconciliationTests(unittest.TestCase):
    def test_explicit_receipt_and_reopened_request(self):
        first = message("a", 1, "Complete your assessment.")
        receipt = message("b", 2, "Hello!\nYou have successfully completed your assessment.")
        again = message("c", 3, "Complete your assessment again.")
        grouped = {"t": [receipt, first]}
        result, = reconcile([task("a")], grouped)
        self.assertEqual(result["state"], "Completed")
        self.assertEqual(result["evidence"], {"source": "b", "line": 1})
        grouped["t"].append(again)
        self.assertEqual(reconcile([task("c")], grouped)[0]["state"], "Open")

    def test_no_false_closure(self):
        request = message("a", 2, "Complete the assessment.")
        for phrase in ["If you have completed your assessment, ignore this.",
                       "You have completed your assessment only if you got a receipt.",
                       "Your assessment is complete?", "Your assessment was due yesterday.",
                       "We received your transcript.", "You have not completed your assessment."]:
            with self.subTest(phrase=phrase):
                result, = reconcile([task("a")], {"t": [request, message("b", 3, phrase)]})
                self.assertEqual(result["state"], "Open")

    def test_transcript_repeat_keeps_both_sources_and_methods_separate(self):
        text = "Data Science Intern. Send us a copy of your academic transcript."
        grouped = {"t": [message("a", 1, text)], "u": [message("b", 3, "Reminder. " + text)]}
        rows = [task(mid, "Submit transcript", method) for method in ("model", "rules") for mid in ("b", "a")]
        groups = reconcile(rows, grouped)
        self.assertEqual([g["indices"] for g in groups], [[1, 0], [3, 2]])
        self.assertTrue(all(g["state"] == "Likely repeat" for g in groups))
        self.assertNotIn("recruit.example", json.dumps(groups))
        self.assertNotIn("academic", json.dumps(groups))

    def test_keep_unrelated_requests_separate(self):
        text = "Data Science Intern. Send us a copy of your academic transcript."
        for other, domain, due in [(text, "other.example", None),
                                    (text.replace("Science", "Analysis"), "recruit.example", None),
                                    (text, "recruit.example", "2027-03-20"),
                                    ("Data Science Intern. Send your latest transcript.", "recruit.example", None)]:
            rows = [task("a", "Submit transcript"), task("b", "Submit transcript", due=due)]
            grouped = {"t": [message("a", 1, text)], "u": [message("b", 2, other, domain)]}
            self.assertEqual(len(reconcile(rows, grouped)), 2)

    def test_interview_time_is_not_completion(self):
        request = message("a", 1, "Design Research Intern. Schedule your interview.")
        details = message("b", 2, "Design Research Intern. Interview details\n11:30 AM\nReschedule")
        result, = reconcile([task("a", "Schedule interview")], {"t": [request], "u": [details]})
        self.assertEqual(result["state"], "Likely booked")
        self.assertEqual(result["evidence"]["line"], 1)

    def test_same_role_requires_review_unless_reference_matches(self):
        for ref, expected in [("", "Check completion"), ("Application ID 512", "Completed")]:
            with self.subTest(ref=ref):
                context = "Design Research Intern. " + ref + "\n"
                request = message("a", 1, context + "Submit your transcript.")
                receipt = message("b", 2, context + "We received your transcript.")
                groups = reconcile([task("a", "Submit transcript")], {"t": [request], "u": [receipt]})
                self.assertEqual(groups[0]["state"], expected)

    def test_two_assessments_one_receipt_is_ambiguous(self):
        a = message("a", 1, "Data Science Intern. Complete coding assessment.")
        b = message("b", 2, "Data Science Intern. Complete math assessment.")
        c = message("c", 3, "Data Science Intern\nYour assessment is complete.")
        result = reconcile([task("a"), task("b")], {"t": [a], "u": [b], "v": [c]})
        self.assertEqual([g["state"] for g in result], ["Open", "Open"])

    def test_reference_conflict_and_canceled_or_failed_rows(self):
        a = message("a", 1, "Data Science Intern. Job ID 111.")
        b = message("b", 2, "Data Science Intern. Job ID 222.\nYour assessment is complete.")
        rows = [task("a"), dict(task("a"), outcome="CANCELED"), {"failed": True}]
        result, = reconcile(rows, {"t": [a], "u": [b]})
        self.assertEqual(result["state"], "Open")
