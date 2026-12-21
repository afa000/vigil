# Vigil

**Which messages are worth interrupting you for?**

Vigil is a personal assistant in development. Its first use case is tracking internship deadlines during focus time. A recruiter moves an assessment, an interview slot expires soon, and a transcript request has no clear due time. Only one of those deserves an immediate interruption.

## Run the prototype

Use Python 3.10+ with the standard library. No installation, account, network connection or API key is required.

```sh
python benchmark.py
python replay.py
python vigil.py
python -m unittest -v
```

All commands work offline using fictional data. The benchmark reads local fixtures. The replays use a simulated clock. Nothing connects to a real inbox, calls a model or sends notifications.

## Inbox benchmark

`python benchmark.py` compares [rule-based extraction](inbox.py) from [12 fictional threads](fixtures/inbox.jsonl) with [separate labels](fixtures/labels.jsonl). Each result shows the predicted event, expected event, supporting line and any errors. Use `python benchmark.py --json` to reproduce the [saved results](fixtures/baseline.json).

| Development measure | Rules v1 | How to read it |
| --- | --- | --- |
| Task precision | 9/9 | Correct new tasks out of proposed new tasks |
| Task recall | 9/10 | Correct new tasks out of labeled new tasks |
| Explicit deadlines | 7/9 | Correct UTC instants out of all explicit deadline events, including the extension and missed requests |
| Exact threads | 10/12 | All events, changes, timestamps and source quotes match, with no extras |

Within a thread, [the scorer](benchmark.py) matches each event once by message ID, owner and action. Only openings count as new tasks. The two uncertain requests produced no invented times. These are development examples written alongside the rules. They cannot estimate performance on unseen mail.

### Follow a failure into the reminder policy

`python replay.py` runs [17 checks](fixtures/replay.jsonl) across nine threads. Each check rebuilds the active tasks using only messages received by that time. The two expected mismatches illustrate different risks.

- **t04** asks “Would you be able to send your availability…?” The rules recognize direct requests and miss the whole task. No reminder appears.
- **t10** asks for two things. The portfolio task is recognized, but the parser cannot read `2027-01-15 02:15 UTC`. The task goes to review instead of alerting.
- **t07** shows a successful update. At 19:30 a new message extends the assessment. At 19:45 the old warning stays quiet. The new warning appears at 21:30.

The rule set assumes one task per action type per thread and one request per line. It recognizes a small set of English requests, month-name dates, 12-hour times and explicit EST, PST or UTC offsets. It does not infer regional time zones. Message IDs suppress repeated delivery. A recognized new request for the same action replaces the earlier version. No external actions are available to message text.

## One evening in focus mode

The original `python vigil.py` demo uses structured inputs. The example permits urgent interruptions until focus ends at 20:00. The reminder window opens one hour before a confirmed deadline. These are example settings.

| Time | Input | Decision |
| --- | --- | --- |
| 19:00 | Assessment due at 20:45 | Hold and recheck at 19:45 |
| 19:00 | Interview response due at 19:45 | Alert now |
| 19:00 | Transcript request without a verified time | Put it in review |
| 19:05 | Same interview request again | Suppress the duplicate |
| 19:15 | Interview response marked complete | Stay quiet |
| 19:30 | Assessment extended to 22:30 | Recheck at focus end |
| 20:00 | Focus ends | Include the assessment in the next briefing |
| 21:30 | New reminder window opens | Alert now |

## How it works

[The policy](vigil.py) accepts the latest structured commitment and a time context. Completion wins first. Missing or elapsed deadlines go to review. During focus, interruptions are disabled unless the user explicitly allows urgent ones. Each immediate alert is remembered by commitment ID and deadline for the life of the process. All outcomes include a reason.

The original demo supplies the latest version at each step. The inbox replay reconstructs it from messages. Neither runs timers or keeps state across restarts. [Policy tests](test_vigil.py) and [benchmark tests](test_inbox.py) cover the decisions and reproduce the baseline, including its known misses.

## Next experiment

Persist task revisions and scheduled checks in SQLite. Extend a deadline, restart twice and verify that only the current check survives. Then cancel the task and verify that nothing fires.

Use fictional fixtures only in this repository. Keep real messages, account credentials and personal databases outside the checkout.
