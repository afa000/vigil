"""Deadline parsing at the boundary between an email, a proposal and the worker."""

import json
import unittest
from datetime import datetime
from unittest.mock import Mock

from inbox import deadline, extract
from model_inbox import MODEL, propose
from reminders import open_store


class DeadlineTests(unittest.TestCase):
    def test_absolute_dates_and_rollovers(self):
        for text, expected in [
            ("due 2028-02-29 00:00 UTC", "2028-02-29T00:00+00:00"),
            ("by December 31, 2027 at 23:59 PST", "2028-01-01T07:59+00:00"),
            ("by 2027-07-03 at 12:01 am EST", "2027-07-03T05:01+00:00"),
            ("by May 5, 2027 at 12:00 UTC.", "2027-05-05T12:00+00:00"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(deadline(text), datetime.fromisoformat(expected))

    def test_relative_date_uses_receipt_in_the_stated_zone(self):
        # It is already March in UTC, but still February 29 in California.
        receipt = datetime.fromisoformat("2028-03-01T00:30:00+00:00")
        for text, expected in [
            ("by today at 5 PM PST", "2028-03-01T01:00+00:00"),
            ("due tomorrow at 00:15 PST", "2028-03-01T08:15+00:00"),
            ("by TOMORROW at 8 AM UTC", "2028-03-02T08:00+00:00"),
            ("by today at 1 PM EST", "2028-02-29T18:00+00:00"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(deadline(text, receipt), datetime.fromisoformat(expected))

    def test_relative_date_requires_an_aware_receipt(self):
        for receipt in (None, datetime(2028, 1, 1)):
            self.assertIsNone(deadline("by tomorrow at 5 PM PST", receipt))

    def test_incomplete_invalid_and_conflicting_times_need_review(self):
        receipt = datetime.fromisoformat("2027-02-01T05:00+00:00")
        for text in [
            "by 2027-02-29 14:00 UTC", "by 2027-03-01 24:00 UTC", "by today at 17:61 EST",
            "by tomorrow at 17:20 PM PST", "by tomorrow at 5:30 EST", "by tomorrow at 5 PST",
            "by tomorrow afternoon", "by today at 3 PM", "by 02/03/2027 11:00 UTC",
            "by today at 4 PM ET", "by today at 5 PM UTC+02:00", "by today at 5 PM EST/PST",
            "by 2027-05-01 13:00 UTC or by tomorrow at 5 PM EST",
            "by today at 3 PM UTC or 4 PM PST", "by today at 3 PM UTC or tomorrow",
            "by today at 3 PM UTC or next Friday", "by today at 3 PM UTC or noon",
            "by 9999-12-31 23:59 PST", "by 2027-03-01 23:59 UTC-5",
        ]:
            with self.subTest(text=text):
                self.assertIsNone(deadline(text, receipt))

    def test_live_proposals_and_rules_anchor_each_revision_to_its_own_message(self):
        first = {"id": "a", "received_at": "2027-12-30T17:00-05:00",
                 "body": "Send references by tomorrow at 12 PM EST."}
        change = {"id": "b", "received_at": "2027-12-31T10:00-05:00",
                  "body": "Send references by tomorrow at 13:00 EST."}
        retry = dict(first, received_at="2028-01-02T11:00-05:00")
        thread = {"id": "year", "messages": [retry, change, first]}
        proposal = {"events": [{"line": i, "action": "send references", "kind": "request"}
                               for i in (1, 2)]}
        api = Mock(return_value={"model": MODEL, "done_reason": "stop", "prompt_eval_count": 90,
                                 "eval_count": 20, "message": {"content": json.dumps(proposal)}})
        result = propose(thread, api)
        self.assertIsNone(result.review)
        self.assertEqual(result.events, extract(thread))
        self.assertEqual([e.due for e in result.events], [
            datetime.fromisoformat("2027-12-31T17:00+00:00"),
            datetime.fromisoformat("2028-01-01T18:00+00:00"),
        ])
        prompt = json.loads(api.call_args.args[1]["messages"][1]["content"])
        self.assertEqual(prompt, [{"line": n, "source": m["id"], "text": m["body"]}
                                  for n, m in enumerate((first, change), 1)])

    def test_worker_import_after_midnight_keeps_the_original_date(self):
        thread = {"id": "relative", "messages": [{
            "id": "a", "received_at": "2027-12-31T22:10-05:00",
            "body": "Submit your transcript by tomorrow at 02:00 EST.",
        }]}
        with open_store(":memory:") as store:
            store.sync(thread, datetime.fromisoformat("2028-01-01T00:30-05:00"))
            self.assertEqual(store.tick(datetime.fromisoformat("2028-01-01T00:59-05:00")), [])
            result, = store.tick(datetime.fromisoformat("2028-01-01T01:00-05:00"))
            self.assertEqual(result[1], "ALERT")
