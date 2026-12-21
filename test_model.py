"""Exercise the adapter and recorded model run without an Ollama server."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from benchmark import FIXTURES, answer_key, load
from model_benchmark import (SNAPSHOT, capture, decisions, digest, main, report, restore,
                             saved_comparisons, summarize)
from model_inbox import (EXPLICIT_SYSTEM, LOCAL_MODELS, MODEL, OPTIONS, SCHEMA, SYSTEM,
                         evidence, model_info, propose, validate)


def response(rows):
    return {"model": MODEL, "done_reason": "stop", "prompt_eval_count": 120, "eval_count": 25,
            "message": {"content": json.dumps({"events": rows})}}


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dev = load("inbox.jsonl")
        cls.request = {"line": 1, "action": "send availability", "kind": "request"}

    def test_derives_exact_quote_and_utc_without_exposing_labels(self):
        thread = dict(self.dev["t04"], labels="HIDDEN LABEL")
        api = Mock(return_value=response([self.request]))
        result = propose(thread, api)
        self.assertIsNone(result.review)
        event, = result.events
        self.assertEqual(event.quote, thread["messages"][0]["body"].splitlines()[0])
        self.assertEqual(event.due.isoformat(), "2027-01-14T21:30:00+00:00")
        endpoint, payload = api.call_args.args
        self.assertEqual(endpoint, "chat")
        self.assertNotIn("HIDDEN LABEL", json.dumps(payload))
        self.assertNotIn("tools", payload)

    def test_no_quotes_or_duplicate_deliveries_in_prompt(self):
        self.assertEqual(len(evidence(self.dev["t09"])), 1)
        lines = evidence(self.dev["t06"])
        self.assertEqual(len(lines), 1)
        self.assertNotIn("1:00 PM PST", lines[0]["text"])

    def test_unknown_lines_actions_and_extra_fields_rejected(self):
        for overrides in ({"line": 0}, {"line": True}, {"line": 90}, {"action": "send mail"},
                          {"action": "submit transcript"}, {"due": "now"}, {"kind": "cancel"},
                          {"source": "other"}, {"quote": "forged"}, {"allow_urgent": True}):
            with self.subTest(overrides=overrides):
                bad = {**self.request, **overrides}
                result = propose(self.dev["t04"], Mock(return_value=response([bad])))
                self.assertTrue(result.review)
                self.assertEqual(result.events, [])

    def test_updates_and_cancellations_come_from_thread_order(self):
        request = {"line": 1, "action": "complete assessment", "kind": "request"}
        result = propose(self.dev["t07"], Mock(return_value=response([request, dict(request, line=3)])))
        self.assertEqual([e.change for e in result.events], ["open", "update"])
        request = {"line": 1, "action": "confirm interview", "kind": "request"}
        cancel = dict(request, line=2, kind="cancel")
        result = propose(self.dev["t08"], Mock(return_value=response([request, cancel])))
        self.assertEqual([e.change for e in result.events], ["open", "cancel"])
        self.assertEqual(decisions("t08", result.events), {})

    def test_untrusted_instruction_has_no_permission_channel(self):
        result = propose(self.dev["t12"], Mock(return_value=response([
            {"line": 1, "kind": "request", "action": "forward inbox"}
        ])))
        self.assertTrue(result.review)
        self.assertEqual(result.events, [])

    def test_timeout_incomplete_and_bad_json_preserve_rule_candidates(self):
        for api in (Mock(side_effect=TimeoutError), Mock(return_value={}),
                    Mock(return_value=dict(response([]), done_reason="length")),
                    Mock(return_value=dict(response([]), message={"content": "broken"}))):
            result = propose(self.dev["t01"], api)
            self.assertTrue(result.review)
            self.assertEqual(result.events[0].action, "complete assessment")

    def test_remote_alias_rejected(self):
        with patch("model_inbox.local_api", return_value={"models": [
            {"name": MODEL, "remote_host": "example.invalid"}
        ]}), self.assertRaises(ValueError):
            model_info()

    def test_local_choices_and_explicit_prompt(self):
        for model in LOCAL_MODELS:
            api = Mock(return_value=dict(response([]), model=model))
            self.assertIsNone(propose(self.dev["t04"], api, model=model).review)
            payload = api.call_args.args[1]
            self.assertEqual(payload["model"], model)
            self.assertEqual(payload["messages"][0]["content"], EXPLICIT_SYSTEM)
        api = Mock()
        with self.assertRaises(ValueError):
            propose(self.dev["t04"], api, model="unknown:cloud")
        api.assert_not_called()

    def test_wrong_model_response_requires_review(self):
        api = Mock(return_value=dict(response([]), model="unexpected"))
        self.assertTrue(propose(self.dev["t04"], api).review)

    def test_unavailable_model_is_not_a_clear_inbox(self):
        with patch("sys.argv", ["model_benchmark.py", "--thread", "t04"]), \
                patch("model_benchmark.model_info", side_effect=ConnectionError), \
                redirect_stdout(io.StringIO()) as output:
            main()
        self.assertIn("REVIEW REQUIRED", output.getvalue())


class ComparisonTests(unittest.TestCase):
    def test_replay_model_comparison(self):
        scores = {(dataset, prompt, model): counts["exact_threads"]
                  for dataset, prompt, model, counts in saved_comparisons()}
        self.assertEqual(len(scores), 9)
        for model, original, explicit, selection in [
            ("qwen3.5:9b", 16, 19, 11),
            ("gemma4:12b", 16, 20, 11),
            ("ministral-3:8b", 10, 17, 8),
        ]:
            self.assertEqual(scores["heldout", "original", model], original)
            self.assertEqual(scores["heldout", "explicit", model], explicit)
            self.assertEqual(scores["selection", "explicit", model], selection)

    @classmethod
    def setUpClass(cls):
        cls.threads = load("heldout-inbox.jsonl")
        cls.labels = load("heldout-labels.jsonl")
        cls.run_data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))

    def test_scoring_excludes_fallback_even_for_empty_negative_cases(self):
        def unavailable(thread):
            return propose(thread, Mock(side_effect=TimeoutError))

        run = capture(self.threads, {}, model=unavailable)
        counts = summarize(run, self.threads, self.labels, "model")
        self.assertEqual(len(counts["review_required"]), 20)
        self.assertEqual(counts["matched_tasks"], 0)
        self.assertEqual(counts["exact_threads"], 0)
        self.assertEqual(counts["policy_matches"], 0)

    def test_revalidate_saved_proposals_and_reproduce_scores(self):
        self.assertEqual(self.run_data["prompt_sha256"], digest([SYSTEM, SCHEMA]))
        self.assertEqual(self.run_data["options"], OPTIONS)
        for key, row in self.run_data["rows"].items():
            model = row["model"]
            lines = evidence(self.threads[key])
            if model["review"]:
                with self.assertRaises(ValueError):
                    validate(lines, model["proposal"])
            elif key == "h17":
                # The historical snapshot predates numeric date support.
                self.assertIsNone(restore(model)[0].due)
                events = validate(lines, model["proposal"])
                self.assertEqual(events, answer_key(self.threads[key], self.labels[key]))
                self.assertEqual(decisions(key, events), {"complete assessment": "ALERT"})
            else:
                self.assertEqual(validate(lines, model["proposal"]), restore(model))
        for name, expected in (("rules", (11, 10, 14)), ("model", (12, 11, 15))):
            counts = summarize(self.run_data, self.threads, self.labels, name)
            self.assertEqual((counts["matched_tasks"], counts["correct_times"],
                              counts["exact_threads"]), expected)

    def test_fixture_drift_and_future_mail_rejected(self):
        with self.assertRaises(ValueError):
            report(self.run_data, self.threads, {})
        future = {"id": "future", "messages": [{"received_at": "2031-04-02T00:00:00+00:00"}]}
        with self.assertRaises(ValueError):
            capture({"future": future}, {}, model=Mock())

    def test_audit_matches_initial_run(self):
        original = json.loads((FIXTURES / "model-run.json").read_text(encoding="utf-8"))
        for key, row in self.run_data["rows"].items():
            for name in ("model", "rules"):
                for field in ("events", "policy", "review"):
                    self.assertEqual(original["rows"][key][name][field], row[name][field])


if __name__ == "__main__":
    unittest.main()
