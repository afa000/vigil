# Vigil

**Which messages are worth interrupting you for?**

Vigil is a personal assistant in development. Its first use case is tracking internship deadlines during focus time. A recruiter moves an assessment, an interview slot expires soon, and a transcript request has no clear due time. Only one of those deserves an immediate interruption.

## Run the prototype

Use Python 3.10+ with the standard library. No installation, account, network connection or API key is required.

```sh
python vigil.py
python -m unittest -v
```

The demo replays eight decisions using fictional data and a simulated clock. It writes to the terminal only. No email is read, model invoked, reminder scheduled or notification sent.

## One evening in focus mode

The example permits urgent interruptions until focus ends at 20:00. The reminder window opens one hour before a confirmed deadline. These are example settings.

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

The caller supplies the latest version at each step. The demo does not reconcile competing messages, run timers or persist state across restarts. [The tests](test_vigil.py) exercise policy behavior. They do not measure email understanding.

## Next experiment

Extract commitments and supporting text from fictional email threads. Compare rules and a language model on the same unseen threads. Replay both through the same policy, measuring missed deadlines alongside unnecessary interruptions. Keep the model separate from permissions and delivery.

Use fictional fixtures only in this repository. Keep real messages, account credentials and personal databases outside the checkout.
