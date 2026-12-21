"""Resolve short recruiting windows against the original Gmail receipt in UTC."""
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

WORDS = "one two three four five six seven eight nine ten eleven twelve".split()
SPAN = (r"(?P<number>[1-9]\d{0,2}|" + "|".join(WORDS) + r")"
        r"(?:\s*\((?P<repeat>\d+)\))?\s+(?P<unit>hours?|days?|weeks?)\b")
WINDOW = re.compile(
    r"\b(?:complete|finish|submit)\s+(?:(?:your|the|this|an?)\s+)?"
    r"(?:(?:online|coding|technical)\s+)?assessment\s+within\s+" + SPAN +
    r"\s+(?:of|after)\s+(?:receiving\s+this\s+(?:email|message)|receipt(?:\s+of\s+this\s+(?:email|message))?)"
    r"(?=\s*(?:[.!?]|$)|\s*\n[ \t]*[*•-](?:\s|$))", re.I)
EXPIRY = re.compile(
    r"\b(?:interview\s+)?invitation\s+(?:will\s+expire|expires)\s+in\s+" + SPAN +
    r"(?=\s*(?:[.!?]|$))", re.I)


@dataclass(frozen=True)
class Timing:
    end: datetime
    estimated: bool
    start: int
    stop: int


def resolve_window(action, message, quote):
    """Use only this message. Never borrow a duration from a different assignment."""
    text = message["body"]
    estimated = action == "schedule interview"
    if estimated:
        pattern = EXPIRY
    elif action == "complete assessment":
        pattern = WINDOW
    else:
        return None
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        return None
    match = matches[0]
    # Reject a negation, conflicting deadline or a different start condition.
    prefix = re.split(r"[.!?\n]", text[:match.start()])[-1]
    if re.search(r"\b(?:not|never|already|if|unless|optional|no longer|do not|don't|may|might)\b", prefix, re.I):
        return None
    if re.search(r"\b(?:within|expires? in|due (?:by|on)|by (?=\d)|instead|extended to|already completed)\b",
                 text[:match.start()] + " " + text[match.end():], re.I):
        return None
    if not estimated and re.search(r"\b(?:second|another|different|other)\s+assessment\b", text, re.I):
        return None
    if estimated and not re.search(r"\b(?:schedule|scheduling|book|choose|select)\b", quote, re.I):
        return None
    raw = match["number"].lower()
    count = int(raw) if raw.isdigit() else WORDS.index(raw) + 1
    if match["repeat"] and str(count) != match["repeat"]:
        return None
    hours = count * {"h": 1, "d": 24, "w": 168}[match["unit"][0].lower()]
    if hours > 24 * 90:
        return None
    try:
        received = datetime.fromisoformat(message["received_at"])
        if received.utcoffset() is None:
            return None
        end = received.astimezone(timezone.utc) + timedelta(hours=hours)
    except (ValueError, OverflowError):
        return None
    return Timing(end, estimated, match.start(), match.end())
