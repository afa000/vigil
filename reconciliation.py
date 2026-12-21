"""Reconcile one selected Gmail snapshot. No model calls or persistent identity store."""
import re
from dataclasses import dataclass
from datetime import datetime, timedelta


ROLE = re.compile(r"(?=\b([a-z]+\s+[a-z]+\s+(?:intern(?:ship)?|engineer|developer|analyst|designer))\b)", re.I)
REFERENCE = re.compile(r"\b(?:requisition|job id|application id)\s*[:#-]?\s*([a-z]*\d[\w-]{2,})\b", re.I)
RECEIPTS = {
    "Complete assessment": r"(?:you have (?:successfully )?completed (?:your|the) (?:coding )?assessment|"
                           r"thank you for completing (?:your|the) (?:coding )?assessment|"
                           r"your (?:coding )?assessment (?:has been submitted|is complete))",
    "Submit transcript": r"we (?:have )?received your (?:academic )?transcripts?",
    "Send references": r"we (?:have )?received your references",
    "Send availability": r"(?:we (?:have )?received your availability|thank you for (?:sending|sharing) your availability)",
    "Upload portfolio": r"we (?:have )?received your portfolio",
    "Schedule interview": r"your interview (?:has been scheduled|is (?:scheduled|confirmed))",
    "Confirm interview": r"(?:your interview is confirmed|thank you for confirming your interview)",
}


@dataclass
class Context:
    thread: str
    received: datetime
    domain: str
    refs: set
    roles: set
    text: str


def context(thread, message):
    text = message["body"].lower()
    return Context(thread, datetime.fromisoformat(message["received_at"]), message.get("domain", ""),
                   set(REFERENCE.findall(text)), {" ".join(role.split()) for role in ROLE.findall(text)}, text)


def related(a, b):
    if a.refs and b.refs and a.refs != b.refs:
        return False
    if a.thread == b.thread:
        return True
    if not a.domain or a.domain != b.domain or abs(a.received - b.received) > timedelta(days=30):
        return False
    if a.refs or b.refs:
        return len(a.refs) == 1 and a.refs == b.refs
    return bool(a.roles & b.roles) and a.domain not in {"gmail.com", "outlook.com", "yahoo.com"}


def repeated(a, b, action):
    if not related(a, b):
        return False
    if action == "Submit transcript":
        # Require repeated delivery instructions, not just a common job title.
        def instructions(text):
            words = re.findall(r"[a-z]+", text)
            return {tuple(words[i-5:i+1]) for i, word in enumerate(words)
                    if i >= 5 and word in ("transcript", "transcripts")}
        return bool(instructions(a.text) & instructions(b.text))
    # Two assessments for one application can be different stages.
    return bool(a.refs and a.refs == b.refs and a.text == b.text)


def completion(action, text):
    pattern = RECEIPTS.get(action)
    if not pattern:
        return None
    match = re.search(r"^" + pattern + r"(?=[.!]|$)", text, re.M)
    if match:
        return "Completed", match
    if action == "Schedule interview" and "interview" in text and re.search(r"\breschedule\b", text):
        slot = re.search(r"\b\d{1,2}:\d{2}\s*(?:am|pm)\b", text)
        if slot and not re.search(r"\b(?:cancelled|canceled|select a time|available slots)\b", text):
            return "Likely booked", slot
    return None


def reconcile(items, grouped):
    """Reference original proposal indices so explanations and excerpts stay inspectable."""
    messages = {m["id"]: context(key, m) for key, batch in grouped.items() for m in batch}
    def info(index):
        return messages[items[index]["source"]]

    groups = []
    candidates = [i for i, row in enumerate(items) if "line" in row and row["outcome"] != "CANCELED"]
    for i in sorted(candidates, key=lambda i: (info(i).received, items[i]["source"])):
        row = items[i]
        action, method = row["action"], row.get("method", "rules")
        for group in groups:
            if group["action"] != action or group["method"] != method:
                continue
            if all(items[j]["due"] == row["due"] and items[j].get("estimate") == row.get("estimate")
                   and repeated(info(j), info(i), action) for j in group["indices"]):
                group["indices"].append(i)
                break
        else:
            groups.append(dict(action=action, method=method, indices=[i]))

    for group in groups:
        indices = group["indices"]
        latest = info(indices[-1])
        group["state"] = "Likely repeat" if len(indices) > 1 else "Open"
        for mid, other in sorted(messages.items(), key=lambda pair: pair[1].received, reverse=True):
            if other.received <= latest.received or not related(latest, other):
                continue
            signal = completion(group["action"], other.text)
            if not signal:
                continue
            state, match = signal
            if latest.thread != other.thread:
                # One receipt must not resolve multiple distinct requests.
                if any(g is not group and g["method"] == group["method"] and g["action"] == group["action"]
                       and info(g["indices"][-1]).received < other.received
                       and related(info(g["indices"][-1]), other) for g in groups):
                    continue
                if state == "Completed" and not (latest.refs and latest.refs == other.refs):
                    state = "Check completion"
            group.update(state=state, evidence=dict(source=mid, line=other.text.count("\n", 0, match.start())))
            break
    return groups
