"""Deterministic, offline extraction for a narrow set of recruiting messages."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from vigil import Commitment


@dataclass(frozen=True)
class Event:
    source: str
    action: str
    change: str
    due: datetime | None
    quote: str
    owner: str = "recipient"


# Each expression describes a request to the recipient at the start of a line.
REQUESTS = {
    "complete assessment": r"complete (?:the |your )?(?:coding )?assessment",
    "confirm interview": r"confirm (?:your |the )?interview(?: slot)?",
    "send availability": r"send (?:your )?availability",
    "send references": r"send (?:your )?references",
    "submit transcript": r"submit (?:a |your )?transcript",
    "upload portfolio": r"upload (?:your )?portfolio",
}
MONTHS = "January February March April May June July August September October November December".split()
OFFSETS = {"EST": -5, "PST": -8, "UTC": 0}
DATE = re.compile(
    r"\b(?:by|due)\s+([A-Za-z]+) (\d{1,2}), (\d{4}) at "
    r"(\d{1,2})(?::(\d{2}))? (AM|PM) (EST|PST|UTC)\b", re.I
)


def deadline(line: str) -> datetime | None:
    """Only accept one explicit date with a recognized fixed zone on this line."""
    matches = DATE.findall(line)
    if len(matches) != 1:
        return None
    month, day, year, hour, minute, period, zone = matches[0]
    if not 1 <= int(hour) <= 12:
        return None
    hour24 = int(hour) % 12 + (12 if period.upper() == "PM" else 0)
    try:
        dt = datetime(int(year), MONTHS.index(month.title()) + 1, int(day),
                      hour24, int(minute or 0), tzinfo=timezone(timedelta(hours=OFFSETS[zone.upper()])))
    except ValueError:
        return None
    return dt.astimezone(timezone.utc)


def extract(thread: dict) -> list[Event]:
    """Rebuild events from a complete thread. Never accept labels or control commands."""
    events = []
    seen = set()
    active = set()
    for message in sorted(thread["messages"], key=lambda m: datetime.fromisoformat(m["received_at"])):
        source = message["id"]
        if source in seen:
            continue
        seen.add(source)
        for raw in message["body"].splitlines():
            line = raw.strip()
            if re.match(r"your interview is cancel(?:l)?ed\b", line, re.I):
                if "confirm interview" in active:
                    events.append(Event(source, "confirm interview", "cancel", None, line))
                    active.remove("confirm interview")
                continue
            if re.match(r"your (?:coding )?assessment is now due\b", line, re.I):
                action = "complete assessment"
            else:
                action = next((key for key, pattern in REQUESTS.items()
                               if re.match(r"(?:please )?" + pattern + r"\b", line, re.I)), None)
            if action is None:
                continue
            change = "update" if action in active else "open"
            events.append(Event(source, action, change, deadline(line), line))
            active.add(action)
    return events


def commitments(thread: dict, as_of: datetime) -> list[Commitment]:
    """Replay only messages already received at the simulated decision time."""
    messages = [m for m in thread["messages"] if datetime.fromisoformat(m["received_at"]) <= as_of]
    current = {}
    for event in extract({"messages": messages}):
        key = f"{thread['id']}:{event.action}"
        if event.change == "cancel":
            current.pop(key, None)
        else:
            current[key] = Commitment(key, event.action, event.source, event.due)
    return list(current.values())
