"""Deterministic, offline extraction for a narrow set of recruiting messages."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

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
    r"\b(?:by|due)\s+"
    r"(?:(?P<month>[a-z]+)\s+(?P<day>\d{1,2}),\s+(?P<year>\d{4})\s+at"
    r"|(?P<numeric>\d{4}-\d{2}-\d{2})(?:\s+at)?"
    r"|(?P<relative>today|tomorrow)\s+at)\s+"
    r"(?:(?P<h12>\d{1,2})(?::(?P<m12>\d{2}))?\s+(?P<period>AM|PM)"
    r"|(?P<h24>\d{2}):(?P<m24>\d{2}))\s+"
    r"(?P<zone>EST|PST|UTC)\b(?!\s*[+/\-])", re.I | re.ASCII
)
# A second time or an alternative date can be ambiguous even without another "by".
OTHER_TIME = re.compile(
    r"\b(?:today|tomorrow|EST|PST|UTC|\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}|\d{1,2}\s*(?:AM|PM))\b"
    r"|\bor\s+(?:by\s+)?(?:\d|[a-z]+\s+\d|[a-z]+day\b|next\b|noon\b|midnight\b)",
    re.I | re.ASCII
)


def deadline(line: str, received_at: datetime | None = None) -> datetime | None:
    """Resolve one zoned deadline. Relative days belong to the source email."""
    match = DATE.search(line)
    if not match or OTHER_TIME.search(line, 0, match.start()) or OTHER_TIME.search(line, match.end()):
        return None
    zone = timezone(timedelta(hours=OFFSETS[match["zone"].upper()]))
    try:
        if match["relative"]:
            if received_at is None or received_at.utcoffset() is None:
                return None
            day = received_at.astimezone(zone).date()
            if match["relative"].lower() == "tomorrow":
                day += timedelta(days=1)
        elif match["numeric"]:
            day = date.fromisoformat(match["numeric"])
        else:
            month = MONTHS.index(match["month"].title()) + 1
            day = date(int(match["year"]), month, int(match["day"]))

        if match["period"]:
            hour = int(match["h12"])
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if match["period"].upper() == "PM" else 0)
            minute = int(match["m12"] or 0)
        else:
            hour, minute = int(match["h24"]), int(match["m24"])
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def unique_messages(thread):
    """Keep the earliest receipt of each message, including on redelivery."""
    seen = set()
    stamped = ((m, datetime.fromisoformat(m["received_at"])) for m in thread["messages"])
    for message, received_at in sorted(stamped, key=lambda entry: entry[1]):
        if message["id"] not in seen:
            seen.add(message["id"])
            yield message, received_at


def extract(thread: dict) -> list[Event]:
    """Rebuild events from a complete thread. Never accept labels or control commands."""
    events = []
    active = set()
    for message, received_at in unique_messages(thread):
        source = message["id"]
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
            events.append(Event(source, action, change, deadline(line, received_at), line))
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
