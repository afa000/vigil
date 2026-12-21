"""Bounded, read-only Gmail access. Bodies live only during extraction or evidence review."""
import base64
import json
import re
from time import perf_counter
from collections import defaultdict
from datetime import datetime, timezone
from email.utils import parseaddr
from html.parser import HTMLParser

import httpx

from inbox import extract
from live_deadlines import resolve_window
from model_inbox import MODEL, model_info, propose
from reconciliation import reconcile
from vigil import Commitment, Context, Policy

ROOT = "https://gmail.googleapis.com/gmail/v1/users/me/"
MAX_MESSAGES = 50
MAX_TEXT = 128_000
EXCLUDE = {"DRAFT", "SENT", "SPAM", "TRASH"}


class InboxError(Exception):
    """Only fixed, non-private messages may cross the API boundary."""


class TextOnly(HTMLParser):
    """Collect visible text without rendering HTML or following external references."""

    def __init__(self):
        super().__init__()
        self.text = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head", "blockquote") or (
                tag == "div" and "gmail_quote" in (dict(attrs).get("class") or "").split()):
            self.hidden.append(tag)
        elif self.hidden and tag == self.hidden[-1]:
            self.hidden.append(tag)
        if tag in ("br", "p", "tr", "div", "li"):
            self.text.append("\n")

    def handle_endtag(self, tag):
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        if tag in ("p", "tr", "div", "li"):
            self.text.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def body(part, depth=0):
    mime = part.get("mimeType", "").lower()
    headers = {h["name"].lower(): h["value"] for h in part.get("headers", [])}
    if depth > 10 or part.get("filename") or "attachment" in headers.get("content-disposition", "").lower():
        return ""
    if mime.startswith("multipart/"):
        children = part.get("parts", [])
        for child in sorted(children, key=lambda p: p.get("mimeType") != "text/plain"):
            text = body(child, depth + 1)
            if text:
                return text
        return ""
    data = part.get("body", {}).get("data", "")
    if mime not in ("text/plain", "text/html") or not data or len(data) > 2 * MAX_TEXT:
        return ""
    try:
        raw = base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True)
        if len(raw) > MAX_TEXT:
            return ""
        text = raw.decode("utf-8")
        if mime == "text/html":
            parser = TextOnly()
            parser.feed(text)
            parser.close()
            text = "".join(parser.text)
    except (ValueError, AssertionError):
        return ""
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if re.match(r"^(On .+ wrote:|[- ]+Original Message[- ]+)$", line, re.I):
            break
        if line and not line.startswith(">"):
            lines.append(line)
    return "\n".join(lines)


class Gmail:
    def __init__(self, token, transport=None):
        self.client = httpx.Client(base_url=ROOT, headers={"Authorization": "Bearer " + token},
                                   timeout=12, follow_redirects=False, trust_env=False, transport=transport)

    def get(self, path, **params):
        with self.client.stream("GET", path, params=params) as response:
            if response.status_code == 401:
                raise InboxError("Google access expired. Disconnect and sign in again.")
            if response.status_code == 429:
                raise InboxError("Gmail is rate limiting requests. Wait before trying again.")
            if response.status_code != 200:
                raise InboxError("Gmail could not complete the request. Check access and try again.")
            chunks = bytearray()
            for chunk in response.iter_bytes():
                if len(chunks) + len(chunk) > 2_000_000:
                    raise InboxError("A Gmail response was too large. Choose a smaller label.")
                chunks.extend(chunk)
            return json.loads(chunks)

    def labels(self):
        rows = self.get("labels", fields="labels(id,name,type)").get("labels", [])
        return {r["id"]: r["name"] for r in rows if r["type"].lower() == "user"}

    def ids(self, label, days):
        ids = {}
        page = ""
        for _ in range(5):
            data = self.get("messages", labelIds=label, q=f"newer_than:{days}d -in:sent -in:drafts",
                            maxResults=MAX_MESSAGES, fields="messages(id),nextPageToken",
                            **({"pageToken": page} if page else {}))
            for row in data.get("messages", []):
                ids[row["id"]] = None
            page = data.get("nextPageToken")
            if not page and len(ids) <= MAX_MESSAGES:
                return list(ids)
            if len(ids) >= MAX_MESSAGES:
                break
        raise InboxError("More than 50 matches or too many pages. Choose fewer days or a smaller label.")

    def message(self, mid, label):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", mid):
            raise InboxError("Invalid Gmail reference. Run another check.")
        data = self.get("messages/" + mid, format="full",
                        fields="id,threadId,internalDate,labelIds,payload")
        labels = set(data["labelIds"])
        if data["id"] != mid or label not in labels or labels & EXCLUDE:
            raise InboxError("A message changed labels. Check the selection again.")
        received = datetime.fromtimestamp(int(data["internalDate"]) / 1000, timezone.utc)
        sender = next((h["value"] for h in data["payload"].get("headers", [])
                       if h["name"].lower() == "from"), "")
        domain = parseaddr(sender, strict=False)[1].lower().partition("@")[2]
        return data["threadId"], {"id": mid, "received_at": received.isoformat(), "domain": domain,
                                  "body": body(data["payload"])}


def scan(gmail, label, days, now, check, *, compare=False, ids=None):
    """Rebuild a complete selection before replacing the previous preview."""
    grouped = defaultdict(list)
    if ids is None:
        ids = gmail.ids(label, days)
    if compare and len(ids) > 5:
        raise InboxError("Local comparison supports up to five messages. Narrow the selection.")
    if compare and ids:
        try:
            model_info()
        except Exception:
            raise InboxError("Start Ollama with gemma4:12b installed or use Check messages for rules.") from None
    for mid in ids:
        check()
        thread, message = gmail.message(mid, label)
        grouped[thread].append(message)
    items = []
    failures = 0
    elapsed = 0.0

    def append_rows(key, messages, events, method, number, failed=False):
        start = len(items)
        latest = {e.action: e for e in events}
        incomplete = any(not m["body"] for m in messages)
        if not latest or incomplete:
            source = next((m["id"] for m in messages if not m["body"]), messages[0]["id"])
            reason = "No readable inline text" if incomplete else "No direct request recognized"
            if failed:
                reason = "Model unavailable, input too long or evidence invalid. Review the original."
            items.append(dict(action="Check original message", source=source, due=None,
                              outcome="REVIEW", reason=reason))
        for action, event in latest.items():
            message = next(m for m in messages if m["id"] == event.source)
            due = event.due
            timing = None
            if not due and event.change != "cancel" and not incomplete:
                timing = resolve_window(action, message, event.quote)
                if timing and not timing.estimated:
                    due = timing.end
            if event.change == "cancel":
                outcome, reason = "CANCELED", "A later message withdrew the request."
            elif incomplete:
                outcome, reason = "REVIEW", "Part of this conversation could not be read."
            elif timing and timing.estimated:
                outcome, reason = "REVIEW", "Invitation expiry estimated from receipt. Verify the start time."
            else:
                task = Commitment(key + ":" + action, action, event.source, due)
                decision, reason = Policy.evaluate(task, Context(now), already_alerted=False)
                outcome = decision.name
            items.append(dict(action=action.capitalize(), source=event.source,
                              line=next(i for m in messages if m["id"] == event.source
                                        for i, line in enumerate(m["body"].splitlines()) if line == event.quote),
                              due=due.isoformat() if due else None,
                              outcome=outcome, reason=reason))
            if timing:
                items[-1]["timingSpan"] = [timing.start, timing.stop]
                if timing.estimated:
                    items[-1]["estimate"] = timing.end.isoformat()
        if compare:
            for item in items[start:]:
                item.update(method=method, thread=number, failed=failed, task="line" in item)

    for number, (key, messages) in enumerate(grouped.items(), 1):
        thread = {"messages": messages}
        append_rows(key, messages, extract(thread), "rules", number)
        if compare:
            check()
            started = perf_counter()
            result = propose(thread, live=True)
            elapsed += perf_counter() - started
            check()
            # The benchmark adapter returns rule events on failure. Never score those as model output.
            failed = result.review is not None
            failures += int(failed)
            append_rows(key, messages, [] if failed else result.events, "model", number, failed)
    if not compare:
        items.sort(key=lambda item: (item["due"] is None, item["due"] or ""))
    return {"count": len(ids), "threads": len(grouped), "label": label, "days": days,
            "checked": now.isoformat(), "items": items,
            "groups": reconcile(items, grouped),
            "comparison": dict(model=MODEL, failed=failures, seconds=round(elapsed, 2)) if compare else None}
