"""Compare inbox rules with separately stored, fictional annotations."""

import argparse
import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from inbox import Event, extract

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load(name):
    records = {}
    for line in (FIXTURES / name).read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        key = record["id"]
        if key in records:
            raise ValueError(f"Duplicate thread {key}")
        records[key] = record
    return records


def answer_key(thread, label):
    messages = {m["id"]: m["body"] for m in thread["messages"]}
    events = []
    for row in label["events"]:
        if not row["quote"] or row["quote"] not in messages[row["source"]]:
            raise ValueError(f"Unsupported label in {thread['id']}")
        due = datetime.fromisoformat(row["due"]) if row["due"] else None
        if due and due.tzinfo is None:
            raise ValueError("Deadline label requires an offset")
        events.append(Event(**{**row, "due": due}))
    return events


def compare(expected, predicted):
    """Match once by message, recipient and action. Score time separately."""
    remaining = list(predicted)
    results = []
    for gold in expected:
        identity = (gold.source, gold.owner, gold.action)
        match = next((p for p in remaining if (p.source, p.owner, p.action) == identity), None)
        if gold in remaining:
            match = gold
        errors = []
        if match is None:
            errors.append("missed event")
        else:
            remaining.remove(match)
            if gold.change != match.change:
                errors.append("wrong change")
            if gold.due != match.due:
                if gold.due is None:
                    errors.append("unsupported time")
                elif match.due is None:
                    errors.append("missing time")
                else:
                    errors.append("wrong time")
            if gold.quote != match.quote:
                errors.append("wrong evidence")
        results.append((gold, match, errors))
    results.extend((None, extra, ["extra event"]) for extra in remaining)
    return results


def serialize(event):
    if event is None:
        return None
    return {**asdict(event), "due": event.due.isoformat() if event.due else None}


def evaluate(extractor=extract):
    threads = load("inbox.jsonl")
    predictions = {key: extractor(thread) for key, thread in threads.items()}
    return score(threads, predictions, load("labels.jsonl"))


def score(threads, predictions, labels):
    if labels.keys() != threads.keys():
        raise ValueError("Thread IDs and label IDs must agree")
    counts = Counter()
    cases = []
    for key, thread in threads.items():
        expected = answer_key(thread, labels[key])
        pairs = compare(expected, predictions[key])
        rows = []
        for gold, pred, errors in pairs:
            counts["expected_tasks"] += int(gold is not None and gold.change == "open")
            counts["predicted_tasks"] += int(pred is not None and pred.change == "open")
            counts["matched_tasks"] += int(bool(gold and pred and gold.change == pred.change == "open"))
            if gold and gold.due is not None:
                counts["explicit_times"] += 1
                counts["correct_times"] += int(pred is not None and pred.due == gold.due)
            counts["unsupported_times"] += int("unsupported time" in errors)
            counts["exact_events"] += int(not errors)
            counts["expected_events"] += int(gold is not None)
            rows.append(dict(expected=serialize(gold), predicted=serialize(pred), errors=errors))
        exact = not any(row["errors"] for row in rows)
        counts["exact_threads"] += int(exact)
        cases.append(dict(id=key, exact=exact, comparisons=rows))
    counts["threads"] = len(cases)
    return {"counts": dict(counts), "cases": cases}


def describe(event):
    if not event:
        return "none"
    when = event["due"] or ("closed" if event["change"] == "cancel" else "review")
    return f"{event['source']} {event['owner']} {event['change']} {event['action']} | {when} | {event['quote']}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print raw predictions and labels")
    args = parser.parse_args()
    report = evaluate()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    for case in report["cases"]:
        print(f"\n{case['id']}  {'PASS' if case['exact'] else 'FAIL'}")
        if not case["comparisons"]:
            print("  Expected and predicted no events")
        for row in case["comparisons"]:
            print("  Expected ", describe(row["expected"]))
            print("  Predicted", describe(row["predicted"]))
            if row["errors"]:
                print("  Errors   ", ", ".join(row["errors"]))
    c = report["counts"]
    print(f"\nTask precision {c['matched_tasks']}/{c['predicted_tasks']} | "
          f"Recall {c['matched_tasks']}/{c['expected_tasks']} | "
          f"Explicit deadlines {c['correct_times']}/{c['explicit_times']} | "
          f"Unsupported times {c['unsupported_times']} | "
          f"Exact threads {c['exact_threads']}/{c['threads']}")


if __name__ == "__main__":
    main()
