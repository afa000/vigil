import json
import tempfile
import unittest
from collections import Counter
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from benchmark import FIXTURES, load
from evaluate_inbox import collect
from inbox_report import RUNS, evaluate, read_run
from model_benchmark import AT, digest
from model_inbox import LOCAL_MODELS, MODEL, NUEXTRACT, NU_TEMPLATE, Result, propose


class ExpandedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.threads = load("expanded-inbox.jsonl")
        cls.labels = load("expanded-labels.jsonl")
        cls.header, cls.rows = read_run(FIXTURES / "expanded-gemma.jsonl", cls.threads)

    def test_frozen_inbox_and_key(self):
        self.assertEqual(self.threads.keys(), self.labels.keys())
        self.assertEqual(len(self.threads), 110)
        messages = [m for thread in self.threads.values() for m in thread["messages"]]
        self.assertEqual(len(messages), 134)
        self.assertEqual(len({m["id"] for m in messages}), 134)
        self.assertTrue(all(datetime.fromisoformat(m["received_at"]) <= AT for m in messages))
        changes = Counter(e["change"] for label in self.labels.values() for e in label["events"])
        self.assertEqual(changes, {"open": 80, "update": 12, "cancel": 8})
        self.assertEqual(digest(self.labels),
                         "1dd71d76b6634812c38fbbc394d604eda21142de4c880e5eddb60728eaf796df")

    def test_only_numbered_evidence_and_model_template(self):
        thread = self.threads["x029"]

        def api(path, data):
            self.assertEqual(path, "chat")
            content = data["messages"][1]["content"]
            expected = json.dumps([{"line": i, "source": m["id"], "text": m["body"]}
                                   for i, m in enumerate(thread["messages"], 1)], ensure_ascii=False)
            if data["model"] == NUEXTRACT:
                expected = "# Template:\n" + json.dumps(NU_TEMPLATE, indent=4) + "\n" + expected
            self.assertEqual(content, expected)
            return {"model": data["model"], "prompt_eval_count": 1, "eval_count": 1,
                    "done_reason": "stop", "message": {"content": '{"events":[]}'}}

        for model in (MODEL, NUEXTRACT):
            self.assertIsNone(propose(thread, api, model=model).review)

    def test_invalid_predictions_never_earn_fallback_or_empty_thread_credit(self):
        keys = ("x001", "x091")
        failed = {k: dict(self.rows[k], proposal=None, review="TimeoutError") for k in keys}
        result = evaluate({k: self.threads[k] for k in keys}, {k: self.labels[k] for k in keys}, failed)
        for field in ("predicted_tasks", "exact_threads", "policy_matches"):
            self.assertEqual(result[field], 0)
        self.assertEqual(result["missed_alerts"], 1)
        self.assertEqual(result["review_required"], list(keys))

    def test_cancellation_and_deadline_change_affect_alerts(self):
        records = self.rows.copy()
        records["x042"] = dict(records["x042"], review=None, proposal={"events": [
            {"action": "complete assessment", "line": 1, "kind": "request"}]})
        result = evaluate(self.threads, self.labels, records)
        self.assertEqual(result["details"]["x042"]["extra_alerts"], ["complete assessment"])
        self.assertEqual(result["details"]["x029"]["extra_alerts"], ["confirm interview"])
        self.assertEqual(result["details"]["x062"]["predicted"], {"confirm interview": "ALERT"})

    def test_incomplete_duplicate_and_changed_inputs_rejected(self):
        header = json.dumps(self.header) + "\n"
        row = json.dumps(self.rows["x001"]) + "\n"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "broken.jsonl"
            for data, reason in [("", "empty"), (header + row, "incomplete"),
                                 (header + row * 2, "Duplicate"),
                                 (json.dumps(dict(self.header, options={})), "mismatch")]:
                path.write_text(data, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, reason):
                    read_run(path, self.threads)

    def test_warmup_failure_unloads_and_preserves_previous_results(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch("evaluate_inbox.model_info", return_value={"digest": "abc"}), \
                patch("evaluate_inbox.local_api", return_value={"models": []}) as api, \
                patch("evaluate_inbox.propose", return_value=Result([], "TimeoutError")):
            path = Path(folder) / "new" / "run.jsonl"
            with self.assertRaisesRegex(RuntimeError, "Warmup failed"):
                collect(MODEL, path)
            api.assert_any_call("generate", {"model": MODEL, "keep_alive": 0})
            self.assertFalse(path.exists())
            path.write_text("saved", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                collect(MODEL, path)
            self.assertEqual(path.read_text(encoding="utf-8"), "saved")

    def test_repeat_pass_agrees_on_all_gemma_proposals_and_review_flags(self):
        for run in ("expanded-gemma-repeat.jsonl", "expanded-gemma-deadlines.jsonl"):
            with self.subTest(run=run):
                header, repeat = read_run(FIXTURES / run, self.threads)
                self.assertEqual(header["digest"], self.header["digest"])
                for key, row in self.rows.items():
                    self.assertEqual(row["proposal"], repeat[key]["proposal"], key)
                    self.assertEqual(row["review"], repeat[key]["review"], key)

    def test_offline_replay(self):
        scores = {"rules": evaluate(self.threads, self.labels)}
        for run in RUNS:
            header, rows = read_run(FIXTURES / f"expanded-{run}.jsonl", self.threads)
            self.assertNotIn(header["model"], scores)
            scores[header["model"]] = evaluate(self.threads, self.labels, rows)
            self.assertEqual(scores[header["model"]]["no_proposal"], 0)
        self.assertEqual(set(scores), {"rules", *LOCAL_MODELS})
        for name, result in scores.items():
            self.assertEqual(result["expected_alerts"], 38)
            self.assertEqual(result["explicit_times"], 83)
            self.assertEqual(len(result["categories"]), 13)
            self.assertEqual(sum(c["correct"] for c in result["categories"].values()),
                             result["exact_threads"], name)
            self.assertEqual(result["unsupported_times"], 0, name)
            expected = 4 if name == "rules" else 6
            self.assertEqual(result["categories"]["time-formats"]["correct"], expected, name)
        self.assertEqual(scores["rules"]["exact_threads"], 70)
        self.assertEqual(scores[MODEL]["exact_threads"], 107)
        self.assertEqual(scores[MODEL]["correct_times"], 81)
        self.assertEqual(scores[MODEL]["misses"], ["x029", "x042", "x091"])
        self.assertEqual(scores[MODEL]["missed_alerts"], 0)
        self.assertEqual(scores[MODEL]["extra_alerts"], 2)
        self.assertEqual(scores["qwen3:14b"]["matched_tasks"], 80)
        self.assertEqual(scores["qwen3:14b"]["predicted_tasks"], 106)
