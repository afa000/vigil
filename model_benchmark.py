"""Compare the local model and rules, or replay the published comparison offline."""

import argparse
import hashlib
import json
import math
import platform
import statistics
from datetime import datetime
from functools import partial
from http.client import HTTPException
from pathlib import Path
from time import perf_counter_ns

from benchmark import FIXTURES, answer_key, load, score, serialize
from inbox import Event, extract
from model_inbox import (EXPLICIT_SYSTEM, LOCAL_MODELS, MODEL, OPTIONS, SCHEMA, SYSTEM,
                         Result, evidence, model_info, propose, validate)
from vigil import Commitment, Context, Policy

SNAPSHOT = FIXTURES / "model-audit.json"
AT = datetime.fromisoformat("2027-02-09T17:00:00-05:00")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def decisions(thread_id, events):
    """One simulated policy check per active action after the last message."""
    active = {}
    for event in events:
        if event.change == "cancel":
            active.pop(event.action, None)
        else:
            active[event.action] = event
    results = {}
    for action, event in active.items():
        item = Commitment(f"{thread_id}:{action}", action, event.source, event.due)
        outcome, _ = Policy.evaluate(item, Context(AT), already_alerted=False)
        results[action] = outcome.name
    return results


def capture(threads, info, model=propose, *, system=EXPLICIT_SYSTEM):
    rows = {}
    for key, thread in threads.items():
        if any(datetime.fromisoformat(m["received_at"]) > AT for m in thread["messages"]):
            raise ValueError("Message arrives after the policy check")
        row = {}
        for name, method in (("rules", extract), ("model", model)):
            start = perf_counter_ns()
            output = method(thread)
            elapsed = (perf_counter_ns() - start) / 1_000_000
            result = Result(output) if name == "rules" else output
            row[name] = {
                "ms": round(elapsed, 4),
                "review": result.review,
                "tokens_in": result.tokens_in, "tokens_out": result.tokens_out,
                "events": [serialize(event) for event in result.events],
                "policy": None if result.review else decisions(key, result.events),
            }
            if name == "model":
                row[name]["proposal"] = result.proposal
        rows[key] = row
    return {
        **info, "python": platform.python_version(), "options": OPTIONS, "think": False,
        "check_at": AT.isoformat(), "prompt_sha256": digest([system, SCHEMA]),
        "threads_sha256": digest(threads), "rows": rows,
    }


def restore(row):
    return [Event(**{**e, "due": datetime.fromisoformat(e["due"]) if e["due"] else None})
            for e in row["events"]]


def summarize(run, threads, labels, name):
    predictions = {}
    timings = []
    matches = 0
    failures = []
    for key, thread in threads.items():
        row = run["rows"][key][name]
        timings.append(row["ms"])
        if row["review"]:
            failures.append(key)
            predictions[key] = []  # Rule fallback candidates never earn model credit.
            continue
        predictions[key] = restore(row)
        gold = answer_key(thread, labels[key])
        replayed = decisions(key, predictions[key])
        if row["policy"] != replayed:
            raise ValueError(f"Policy replay changed for {key}. Check the saved run.")
        matches += int(replayed == decisions(key, gold))
    report = score(threads, predictions, labels)
    counts = report["counts"]
    counts["exact_threads"] -= sum(c["id"] in failures and c["exact"] for c in report["cases"])
    return {
        **counts, "policy_matches": matches, "review_required": failures,
        "misses": [c["id"] for c in report["cases"] if not c["exact"] or c["id"] in failures],
        "median_ms": round(statistics.median(timings), 4),
        "p95_ms": sorted(timings)[math.ceil(len(timings) * .95) - 1],
    }


def report(run, threads, labels, inspect=None):
    if (run["threads_sha256"] != digest(threads) or run["labels_sha256"] != digest(labels)
            or run["check_at"] != AT.isoformat() or run["rows"].keys() != threads.keys()):
        raise ValueError("Snapshot and evaluation inputs differ")
    if inspect:
        if inspect not in threads:
            raise ValueError("Unknown held-out thread")
        print(json.dumps({"thread": threads[inspect], "expected": labels[inspect],
                          **run["rows"][inspect]}, indent=2))
        return
    for name in ("rules", "model"):
        c = summarize(run, threads, labels, name)
        print(f"{name}: precision {c['matched_tasks']}/{c['predicted_tasks']}, "
              f"recall {c['matched_tasks']}/{c['expected_tasks']}, "
              f"deadlines {c['correct_times']}/{c['explicit_times']}, "
              f"exact threads {c['exact_threads']}/{c['threads']}, "
              f"policy matches {c['policy_matches']}/{c['threads']}")
        print(f"  median {c['median_ms']} ms, p95 {c['p95_ms']} ms, "
              f"review required {c['review_required']}, misses {c['misses']}")
    tokens = [sum(row["model"][field] for row in run["rows"].values())
              for field in ("tokens_in", "tokens_out")]
    print(f"Model tokens: {tokens[0]} input, {tokens[1]} output | local inference, no API charges")
    for key, row in run["rows"].items():
        if row["model"]["review"] or row["model"]["events"] != row["rules"]["events"]:
            print(f"{key}: rules {row['rules']['policy']} | model {row['model']['policy']}"
                  f" | review {row['model']['review']}")


def saved_comparisons():
    """Revalidate compact model proposals without contacting Ollama."""
    records = json.loads((FIXTURES / "model-comparison.json").read_text(encoding="utf-8"))
    for record in records:
        dataset = record["dataset"]
        threads = load(f"{dataset}-inbox.jsonl")
        labels = load(f"{dataset}-labels.jsonl")
        system = EXPLICIT_SYSTEM if record["prompt"] == "explicit" else SYSTEM
        if (record["threads_sha256"] != digest(threads) or record["labels_sha256"] != digest(labels)
                or record["prompt_sha256"] != digest([system, SCHEMA])
                or record["options"] != OPTIONS or record["check_at"] != AT.isoformat()
                or record["rows"].keys() != threads.keys()):
            raise ValueError("Model comparison inputs changed")
        rows = {}
        for key, saved in record["rows"].items():
            try:
                events = validate(evidence(threads[key]), saved["proposal"])
                review = None
            except ValueError as exc:
                events, review = [], str(exc)
            if review != saved["review"]:
                raise ValueError(f"Validation changed for {key}")
            rows[key] = {"model": {"ms": saved["ms"], "review": review,
                                   "events": [serialize(e) for e in events],
                                   "policy": None if review else decisions(key, events)}}
        counts = summarize({"rows": rows}, threads, labels, "model")
        yield dataset, record["prompt"], record["model"], counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Run the local model on the held-out set")
    mode.add_argument("--thread", help="Try one fictional development thread, e.g. t04")
    mode.add_argument("--inspect", help="Show one saved comparison with evidence, e.g. h16")
    mode.add_argument("--compare", action="store_true", help="Replay model and prompt comparisons offline")
    parser.add_argument("--model", choices=LOCAL_MODELS)
    parser.add_argument("--prompt", choices=("original", "explicit"))
    parser.add_argument("--dataset", choices=("heldout", "selection"), help="Fictional set for --live")
    parser.add_argument("--save", type=Path, help="Save a fresh --live run to a new file")
    args = parser.parse_args()
    if args.save and not args.live:
        parser.error("--save requires --live")
    if (args.model or args.prompt) and not (args.live or args.thread):
        parser.error("--model and --prompt require --thread or --live")
    if args.dataset and not args.live:
        parser.error("--dataset requires --live")
    dataset = args.dataset or "heldout"
    model = args.model or MODEL
    system = SYSTEM if args.prompt == "original" else EXPLICIT_SYSTEM
    adapter = partial(propose, model=model, system=system)
    threads = load(f"{dataset}-inbox.jsonl")
    try:
        if args.compare:
            for group, prompt, name, counts in saved_comparisons():
                print(f"{group:10} {prompt:9} {name:16} "
                      f"exact {counts['exact_threads']:2}/{counts['threads']}  "
                      f"extra tasks {counts['predicted_tasks'] - counts['matched_tasks']}  "
                      f"rejected {len(counts['review_required']):2}  "
                      f"median {counts['median_ms']:6.0f} ms")
            return
        if args.thread:
            example = load("inbox.jsonl").get(args.thread)
            if not example:
                parser.error("Unknown development thread")
            try:
                model_info(model)
            except (OSError, HTTPException, ValueError, KeyError):
                result = Result(extract(example), review="local model unavailable")
            else:
                result = adapter(example)
            if result.review:
                print(f"REVIEW REQUIRED ({result.review}). Rule candidates only.")
            for event in result.events:
                print(serialize(event))
            if not result.events:
                print("No candidate events")
            return
        if args.live:
            info = model_info(model)
            run = capture(threads, info, adapter, system=system)
            labels = load(f"{dataset}-labels.jsonl")
            run["labels_sha256"] = digest(labels)
            if args.save:
                with args.save.open("x", encoding="utf-8") as f:
                    json.dump(run, f, indent=2)
                    f.write("\n")
        else:
            run = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
            labels = load("heldout-labels.jsonl")
        prompt_name = "explicit" if run["prompt_sha256"] == digest([EXPLICIT_SYSTEM, SCHEMA]) else "original"
        print(f"{run['model']} | {run['digest'][:12]} | {prompt_name} | {'live' if args.live else 'saved run'}")
        report(run, threads, labels, args.inspect)
    except (OSError, HTTPException, ValueError, KeyError) as exc:
        parser.exit(1, f"Comparison unavailable, review required: {exc}\n")


if __name__ == "__main__":
    main()
