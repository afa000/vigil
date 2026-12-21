"""Replay synthetic commitments. No account, clock, model or notifications required."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum


class Decision(str, Enum):
    ALERT = "Alert now"
    HOLD = "Hold"
    DIGEST = "Next briefing"
    REVIEW = "Review deadline"
    SILENT = "Stay quiet"


@dataclass(frozen=True)
class Commitment:
    key: str
    title: str
    source: str
    due: datetime | None
    done: bool = False


@dataclass(frozen=True)
class Context:
    now: datetime
    focus_until: datetime | None = None
    allow_urgent: bool = False
    lead: timedelta = timedelta(hours=1)


class Policy:
    """One session. Only simulated immediate alerts consume a deduplication key."""

    def __init__(self):
        self.alerted: set[tuple[str, datetime]] = set()

    def decide(self, item: Commitment, ctx: Context) -> tuple[Decision, str]:
        key = (item.key, item.due)
        result = self.evaluate(item, ctx, already_alerted=key in self.alerted)
        if result[0] == Decision.ALERT:
            self.alerted.add(key)
        return result

    @staticmethod
    def evaluate(item: Commitment, ctx: Context, *, already_alerted: bool) -> tuple[Decision, str]:
        """Evaluate without recording delivery. The caller owns alert history."""
        if item.done:
            return Decision.SILENT, "Completed"
        if item.due is None:
            return Decision.REVIEW, "No confirmed time. Keep in the review queue."
        if item.due <= ctx.now:
            return Decision.REVIEW, "Deadline reached. Check status before rescheduling."
        if already_alerted:
            return Decision.SILENT, "Already alerted for this deadline"
        remind_at = item.due - ctx.lead
        if ctx.focus_until and ctx.focus_until > ctx.now:
            if not ctx.allow_urgent:
                return Decision.HOLD, "Focus mode blocks every interruption"
            if remind_at > ctx.now:
                recheck = min(remind_at, ctx.focus_until).astimezone(ctx.now.tzinfo)
                return Decision.HOLD, f"Recheck at {recheck:%H:%M %z}"
        if remind_at > ctx.now:
            return Decision.DIGEST, "Outside the reminder window"
        local_due = item.due.astimezone(ctx.now.tzinfo)
        return Decision.ALERT, f"Due at {local_due:%H:%M %z} within the reminder window"


def demo():
    # All times are synthetic, on the same evening at a fixed offset.
    def at(time):
        return datetime.fromisoformat(f"2027-01-14T{time}:00-05:00")

    policy = Policy()
    assessment = Commitment("a", "Coding assessment", "mail-01", at("20:45"))
    interview = Commitment("b", "Confirm interview slot", "mail-02", at("19:45"))
    ambiguous = Commitment("c", "Submit transcript", "mail-03", None)
    updated = replace(assessment, due=at("22:30"), source="mail-04")
    for time, item in [
        ("19:00", assessment),
        ("19:00", interview),
        ("19:00", ambiguous),
        ("19:05", interview),
        ("19:15", replace(interview, done=True)),
        ("19:30", updated),
        ("20:00", updated),
        ("21:30", updated),
    ]:
        ctx = Context(at(time), focus_until=at("20:00"), allow_urgent=True)
        action, reason = policy.decide(item, ctx)
        print(f"{time}  {item.title} [{item.source}]  -> {action.value}\n       {reason}")


if __name__ == "__main__":
    demo()
