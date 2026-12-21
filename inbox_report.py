"""Offline scoring of the expanded inbox. No model server or mailbox required."""

import argparse
import json
from collections import Counter
from pathlib import Path

from benchmark import FIXTURES, answer_key, load, serialize
from inbox import extract
from model_benchmark import AT, decisions, digest, summarize
from model_inbox import (EXPLICIT_SYSTEM, NUEXTRACT, NU_TEMPLATE, OPTIONS, SCHEMA,
                         evidence, validate)

RUNS = ("gemma", "qwen", "ministral", "phi", "nuextract", "qwen35", "ministral8")


def read_run(path, threads):
    with path.open(encoding="utf-8") as f:
        first = f.readline()
        if not first:
            raise ValueError(f"{path.name}: empty run")
        header = json.loads(first)
        if (header["threads_sha256"] != digest(threads) or header["options"] != OPTIONS
                or header["prompt_sha256"] != digest([EXPLICIT_SYSTEM, SCHEMA])
                or header["check_at"] != AT.isoformat()):
            raise ValueError(f"{path.name}: input or settings mismatch")
        if header["model"] == NUEXTRACT and header["template_sha256"] != digest(NU_TEMPLATE):
            raise ValueError("NuExtract template changed")
        records = {}
        for line in f:
            row = json.loads(line)
            if row["id"] in records:
                raise ValueError(f"Duplicate row {row['id']}")
            records[row["id"]] = row
    if records.keys() != threads.keys():
        raise ValueError(f"{path.name}: incomplete or unknown threads")
    return header, records


def replay_row(row, thread):
    if row["proposal"] is None:
        if not row["review"]:
            raise ValueError("Missing proposal without review flag")
        return []
    try:
        events = validate(evidence(thread), row["proposal"])
    except ValueError as exc:
        if str(exc) != row["review"]:
            raise ValueError(f"Rejection changed for {thread['id']}") from exc
        return []
    if row["review"]:
        raise ValueError(f"Unexpected review flag for {thread['id']}")
    return events


def alerts(outcomes):
    return {action for action, outcome in outcomes.items() if outcome == "ALERT"}


def evaluate(threads, labels, records=None):
    """Charge rejected threads for missed work. Never credit rule fallbacks."""
    if labels.keys() != threads.keys():
        raise ValueError("Thread IDs and label IDs must agree")
    totals = Counter()
    categories = {}
    rows = {}
    details = {}
    for key, thread in threads.items():
        label = labels[key]
        gold = answer_key(thread, label)
        record = records[key] if records is not None else None
        review = record["review"] if record else None
        actual = replay_row(record, thread) if record else extract(thread)
        expected = decisions(key, gold)
        proposed = decisions(key, actual)
        missing, extra = alerts(expected) - alerts(proposed), alerts(proposed) - alerts(expected)
        totals["expected_alerts"] += len(alerts(expected))
        totals["missed_alerts"] += len(missing)
        totals["extra_alerts"] += len(extra)
        for change in ("update", "cancel"):
            wanted = [e for e in gold if e.change == change]
            totals[change + "_total"] += len(wanted)
            totals[change + "_correct"] += sum(e in actual for e in wanted)
        rows[key] = {"output": {
            "events": [serialize(e) for e in actual], "review": review,
            "policy": None if review else proposed, "ms": record["ms"] if record else 0,
        }}
        category = categories.setdefault(label["category"], {"total": 0, "correct": 0})
        category["total"] += 1
        details[key] = {"review": review, "expected": expected, "predicted": proposed,
                        "missed_alerts": sorted(missing), "extra_alerts": sorted(extra)}
    result = summarize({"rows": rows}, threads, labels, "output")
    for key in threads:
        if key not in result["misses"]:
            categories[labels[key]["category"]]["correct"] += 1
    if records is None:
        result["median_ms"] = result["p95_ms"] = None
    else:
        for field in ("tokens_in", "tokens_out"):
            result[field] = sum(r[field] for r in records.values())
        result["no_proposal"] = sum(r["proposal"] is None for r in records.values())
    return {**result, **totals, "categories": categories, "details": details}


def print_score(name, result):
    def ratio(num, den):
        return f"{result[num]}/{result[den]}"

    times = "-" if result["median_ms"] is None else f"{result['median_ms']:.0f}/{result['p95_ms']:.0f}"
    print(f"{name:17} {ratio('exact_threads', 'threads'):>7} "
          f"{ratio('matched_tasks', 'predicted_tasks'):>8} "
          f"{ratio('matched_tasks', 'expected_tasks'):>7} "
          f"{ratio('correct_times', 'explicit_times'):>7} "
          f"{ratio('cancel_correct', 'cancel_total'):>7} "
          f"{len(result['review_required']):>6} {result['missed_alerts']:>6} "
          f"{result['extra_alerts']:>5} {times:>12}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--json", action="store_true", help="Include categories and per-thread outcomes")
    modes.add_argument("--case", help="Inspect one thread across all models, e.g. x029")
    parser.add_argument("--runs", nargs="+", type=Path, help="Score specific saved JSONL runs")
    args = parser.parse_args()
    threads = load("expanded-inbox.jsonl")
    labels = load("expanded-labels.jsonl")
    scores = {"rules": evaluate(threads, labels)}
    if args.case and args.case not in threads:
        parser.error("Unknown expanded thread ID")
    proposals = {}
    for path in args.runs or [FIXTURES / f"expanded-{name}.jsonl" for name in RUNS]:
        header, records = read_run(path, threads)
        name = "NuExtract 2.0 8B" if header["model"] == NUEXTRACT else header["model"]
        if name in scores:
            parser.error(f"Duplicate model {name}")
        scores[name] = evaluate(threads, labels, records)
        if args.case:
            proposals[name] = records[args.case]["proposal"]
    if args.case:
        key = args.case
        print(json.dumps({
            "thread": threads[key], "labels": labels[key],
            "decisions": {name: result["details"][key] for name, result in scores.items()},
            "proposals": proposals,
        }, indent=2))
        return
    if args.json:
        print(json.dumps(scores, indent=2))
        return
    print("Model               Exact    Prec.  Recall   Times  Cancel Reject Missed Extra   p50/p95 ms")
    for name, result in scores.items():
        print_score(name, result)
    print(f"Missed and extra refer to simulated alerts at {AT.isoformat()} "
          f"({scores['rules']['expected_alerts']} expected).")


if __name__ == "__main__":
    main()
