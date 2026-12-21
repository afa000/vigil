"""Run selected decision checks against extracted commitments, without a real timer."""

from dataclasses import replace
from datetime import datetime

from benchmark import load
from inbox import commitments
from vigil import Context, Policy


def replay(thread, scenario):
    def at(time):
        return datetime.fromisoformat(f"{scenario['day']}T{time}:00{scenario['offset']}")

    policy = Policy()
    completed = set()
    for probe in scenario["probes"]:
        now = at(probe["time"])
        task = probe["task"]
        if probe.get("completed"):
            completed.add(task)
        focus = at(probe["focus_until"]) if probe.get("focus_until") else None
        ctx = Context(now, focus_until=focus, allow_urgent=probe.get("allow_urgent", False))
        items = {item.title: item for item in commitments(thread, now)}
        if task in items:
            item = replace(items[task], done=task in completed)
            decision, reason = policy.decide(item, ctx)
            actual = decision.name
            source = item.source
        else:
            actual, reason, source = "ABSENT", "No active commitment", "-"
        expected = probe["decision"]
        if expected == "ALERT":
            start, end = scenario["windows"][task]
            if not at(start) <= now < at(end):
                raise ValueError(f"Expected alert outside labeled window in {thread['id']}")
        yield dict(time=probe["time"], task=task, source=source, expected=expected,
                   actual=actual, reason=reason)


def main():
    threads = load("inbox.jsonl")
    for key, scenario in load("replay.jsonl").items():
        for step in replay(threads[key], scenario):
            print(f"{key} {step['time']} {step['task']} [{step['source']}] "
                  f"{step['actual']} | {step['reason']}")
            if step["actual"] != step["expected"]:
                print(f"  MISMATCH: expected {step['expected']}")


if __name__ == "__main__":
    main()
