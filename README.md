# Vigil

**Which messages are worth interrupting you for?**

Vigil is a personal assistant in development. Its first use case is tracking internship deadlines during focus time. A recruiter moves an assessment, an interview slot expires soon, and a transcript request has no clear due time. Only one of those deserves an immediate interruption.

## Run the local dashboard

The [React and TypeScript dashboard](dashboard/src/main.tsx) shows a fictional evening of internship reminders. Inspect a recruiter's exact wording, correct a deadline, preview focus mode and advance a simulated clock to see which alerts Vigil would log. The dashboard uses the same local Python rules, policy and SQLite store as the CLI.

From the repository root, run the following in PowerShell. The dashboard was tested with Python 3.14, Node.js 24 and Chrome. Setup downloads packages. The running app uses local assets, including the font and icons.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dashboard.txt
npm --prefix dashboard ci
npm --prefix dashboard run build
.\.venv\Scripts\python dashboard_api.py
```

Open [Vigil on this machine](http://127.0.0.1:8765). On macOS or Linux, use `.venv/bin/python` for the virtual environment. For later sessions, just start the server again. Rebuild after changing the frontend. Ctrl+C stops the server.

### Try the evening demo

1. Open **Submit transcript** in **Needs review**. Read the email, choose **Correct** and set January 14, 2027 at 9:10 PM EST. The new check is 8:10 PM. Reload to verify the change survived.
2. Choose one hour and **Start focus**. Toggle urgent alerts in the preview. Strict focus would let the 7:45 PM interview deadline pass. Confirm strict focus, then inspect **Held in focus**.
3. Advance **Demo clock** by 30 minutes. Open **Complete coding assessment**. The recruiter extended it from 8:45 to 10:30 PM. The next check moved to 9:30 PM. End focus and inspect **Activity** for the interview alert.
4. Try snoozing a pending check, marking a reminder done or pausing Vigil. While paused, advancing the clock leaves imports and checks pending. Resume to catch up. **Settings → Reset demo** clears only this demo's reminders and history after confirmation.

### Data and controls

The [FastAPI server](dashboard_api.py) binds to loopback. It checks the host, origin and a per-process write token. Run it on a trusted single-user machine and keep it off public networks. Use fictional inputs in the demo. Gmail is a separate, opt-in preview.

### Optional read-only Gmail preview

1. Enable the Gmail API in a dedicated Google Cloud project. Configure Google Auth Platform for Testing, add your test account and create a [Desktop OAuth client](https://developers.google.com/identity/protocols/oauth2/native-app). Save its JSON outside the checkout at `%LOCALAPPDATA%\Vigil\client_secret.json` on Windows or `~/.config/Vigil/client_secret.json` elsewhere. The temporary server disables this integration.
2. In Gmail, apply a custom label to a few fictional recruiting messages and their updates. Open [Live inbox](http://127.0.0.1:8765/#inbox), review the disclosure and sign in. Google's [gmail.readonly permission](https://developers.google.com/workspace/gmail/api/auth/scopes) covers the mailbox. Vigil enforces the label filter locally through its requests.
3. Choose **Load labels**, pick a custom label and select 1, 7 or 30 days. **Check messages** reads up to 50 [matching messages](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list). A later cancellation outside that selection may be missed. A failed or oversized check preserves the last complete preview. Check its timestamp. Open a proposal to fetch a short excerpt again.
4. **Pause Gmail** blocks new reads. **Clear preview** forgets the results and labels. **Disconnect** also asks Google to revoke the project's grant. If revocation fails or the server closes first, remove access in [Google Account connections](https://myaccount.google.com/connections).

The preview uses the real clock. Vigil never sends mail or writes message bodies to SQLite. It processes inline plain text or stripped HTML and skips attachments. Check the original for ambiguous dates and missing context. The default session holds the access token, labels and proposals in memory for up to one hour. Closing a tab alone leaves that session active. Use Disconnect before leaving a shared screen. Run the server as shown above to keep OAuth callback URLs out of access logs.

### Ask Vigil

Open **Live inbox → Ask Vigil**. Questions use the tasks already on the dashboard. No Google sign-in is required for saved tasks. Familiar questions such as “What needs review?” take a direct route through local rules without loading a model. For more flexible wording, start Ollama with `gemma4:12b` installed on this computer. If the model is unavailable, busy or returns invalid output, Vigil falls back to keywords. Each reply identifies which method was used.

| Try asking | What Vigil checks |
| --- | --- |
| What should I do before gaming tonight? | The standard briefing order, estimates and timing conflicts |
| I have 30 minutes. Where should I start? | Whether the first task's estimate fits a whole-minute or whole-hour budget |
| Which tasks am I at risk of missing? | Work starting within the hour, workload conflicts and deadlines needing review |
| What about the second one? | The second result in the current list |
| When is it due? | The selected task’s saved deadline, if known |
| What about the next one? | The following item in the same order |
| Show the list again | The original results with their original numbers |
| How does feedback affect my list? | Personalized preview positions against the standard order |
| What did my emails say? | Proposal groups from the last manual or monitored check, with links to the preview |
| Why are my alerts held? | Current monitoring, desktop alerts and focus state |

The [local classifier](assistant_intent.py) receives questions and the previous topic only. It has no tools. The dashboard [builds the response](dashboard/src/answers.ts) from local data and the existing scheduler. Selecting a result keeps its original number. “It” refers to the selected item or the only result. If several are possible, choose a number first. A fresh list replaces the selection. A wrong topic can produce an irrelevant response. Chat cannot send mail, start an inbox scan or change Gmail.

#### Manage tasks in conversation

Type a command, dictate it using **Hold to talk**, or start it with “Hey Vigil” in hands-free mode. The [command parser](dashboard/src/taskCommands.ts) matches supported requests in the browser before question classification. Generated replies and email text cannot run commands.

| Try saying | Result after confirmation |
| --- | --- |
| Remind me to practice in 20 minutes | Save a personal reminder with a local time |
| Remind me to apply tomorrow at 3 PM | Save a reminder for tomorrow afternoon |
| What needs review? Then, in a separate turn, mark the second task as important | Prioritize the second active task in that answer |
| Snooze the first task for 15 minutes | Hide it until the wake time, which must precede its deadline |
| Mark that task as completed | Close the single task referenced by the last answer |
| Mark the first task as useful now | Replace its feedback rating |
| Start gaming mode for two hours | Hold alerts for two hours while monitoring is on |
| End focus | Resume normal alert checks |

Review the title and local time, then choose **Confirm change** within one minute or **Cancel change**. Hands-free reads the proposal aloud and stops listening. Voice alone cannot confirm. A task change clears the chat. Existing tasks use an ID and a revision to reject stale edits. Use an active task title or a number from the previous answer. For multiple matches, repeat the command with a number from the displayed list. Unsaved proposals cannot be edited this way.

Use whole minutes or hours, or supply a future time today or tomorrow with AM or PM. If asked for clarification, include the day and time in your next message. Personal reminders are local saved tasks. Creating one leaves monitoring and alerts unchanged. Enable **Monitor saved tasks** and **Enable desktop alerts** separately for Windows notifications.

The last eight exchanges stay in the open view. **Clear chat**, leaving the view, reloading, changing tasks or replacing the preview clears the conversation. Vigil does not store a transcript. Keep Ollama local and prompt logging disabled. Avoid putting secrets in questions.

### Use voice in Ask Vigil

On Windows with the US English desktop speech recognizer and a local voice installed, open the loopback dashboard in Chrome. Start with an empty question.

1. Press **Hold to talk** or focus it and hold Space or Enter. Allow microphone access if prompted. Hold again if you released while waiting.
2. Wait for **Listening**, then say “What needs review?” Release to transcribe, or press Escape to discard. Capture ends after 12 seconds.
3. Check the editable question, correct any mistakes and select **Send question**. Try “What about the second one?” as a follow-up.
4. Choose **Read reply** to hear the latest answer summary. It can include private task details. **Stop speaking** or Escape ends playback.

The [browser](dashboard/src/Voice.tsx) sends mono 16 kHz PCM to the loopback server. The [speech service](voice.py) processes recordings through in-memory pipes. Vigil saves no audio files. Hold-to-talk drafts require review and submission. Typing stays available if voice fails.

#### Hands-free questions

With local Whisper installed, choose **Enable hands-free** in a private setting. Keep the dashboard focused. Stay quiet while Vigil samples room noise, then wait for **Listening**.

1. Say “Hey Vigil, what needs review?” as one utterance. Pause at the end. The question is submitted automatically and the answer summary plays aloud.
2. Wait for **Listening** again. Say “Hey Vigil, what about the second one?” By default each turn requires the wake phrase. A wake phrase on its own prompts you to repeat the full question.
3. Use **Stop listening** or Escape at any time. While listening you can also say “Hey Vigil, stop listening.” Switching tabs, losing focus or leaving the view stops capture. Each session ends after five minutes and requires a fresh opt-in.

**Optional quick follow-ups.** Turn on **Quick follow-ups** before enabling hands-free. After a spoken answer with results, wait for **Follow-up open**. Start your next question within eight seconds. Try “What about the second one?” and, after that reply, “What’s its deadline?” The browser allows one speech attempt per window. Only specific read-only phrases qualify without “Hey Vigil”. Nearby voices can trigger a spoken reply. After a timeout or ignored clip, use the wake phrase again. Task commands always require the wake phrase in hands-free mode and a separate confirmation click. Stopping hands-free resets the option.

**In a noisy room.** Leave normal background sound playing during calibration. Vigil requests browser noise suppression and echo cancellation, then continues estimating the room level while listening. A steady change such as a fan starting can become the new baseline. Brief clicks and quieter beats are less likely to interrupt the pause at the end of a question. The detector keeps a short lead-in to catch the beginning of “Hey” and retains only level measurements between turns. If a game or another speaker is louder than your voice, use **Hold to talk** to choose the recording boundaries yourself.

**Privacy and limitations.** While enabled, the [browser detector](dashboard/src/utterance.ts) buffers nearby sound and sends speech-like clips to local Whisper, including speech without the wake phrase. The server checks the start of the transcript and discards nonmatches. Only the question after a match reaches the assistant. Anyone nearby or a recording could trigger a reply, which may include private details. There is no speaker verification. The microphone pauses during transcription, chat and playback. Use the button or Escape to interrupt playback.

This uses transcription after a pause, so noise, long pauses and misheard names can cause missed or unintended activations. Continuous clips reaching 12 seconds are discarded. Hands-free requires Whisper and stops on recognizer failure. Hold to talk retains the Windows fallback.

#### Local Whisper recognition

Vigil prefers Whisper when installed and labels each draft with the recognizer used. Windows desktop speech uses a small phrase grammar alongside dictation if Whisper is missing, fails, times out after 12 seconds or returns unusable text. A completely silent digital recording is rejected immediately. A plausible but wrong transcript can still pass through. Check names and times before sending.

For the tested Windows x64 setup, use these two downloads once. Skip this step if both files are already installed.

1. Extract `whisper-bin-x64.zip` from the [whisper.cpp v1.9.2 release](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.9.2) into `%LOCALAPPDATA%\Vigil\WhisperTrial\cpu`. Keep the DLLs alongside `Release\whisper-cli.exe`.
2. Save the [English base Q5_1 model](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-base.en-q5_1.bin) as `%LOCALAPPDATA%\Vigil\WhisperTrial\base.bin`.

Recognition runs on the CPU without a network connection. To use Windows speech alone, rename the model file. The recognizer and playback engine are independent.

#### Optional relaxed Piper voice

**Read reply** prefers the US English Lessac medium voice when installed. The [Piper worker](piper_reply.py) uses a length scale of 1.18 and 230 ms between sentences. The [local process manager](piper_worker.py) reuses the loaded voice between replies and closes it after 60 idle seconds. Replies travel through pipes and are never cached. Missing files, failed synthesis, silence or a 12-second timeout trigger Windows desktop speech. If both engines fail, the answer remains readable.

To install on Windows, run the following in PowerShell. Skip installation if the environment and voice files are already in place.

```powershell
$folder = Join-Path $env:LOCALAPPDATA 'Vigil\VoiceComparison'
py -m venv "$folder\venv"
& "$folder\venv\Scripts\python.exe" -m pip install "piper-tts==1.9.2"
```

Download both `en_US-lessac-medium.onnx` and `en_US-lessac-medium.onnx.json` from the [Lessac medium voice directory](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) directly into `$folder`. Keep the original filenames. [Piper](https://github.com/OHF-Voice/piper1-gpl) and the model are separate downloads. Playback needs no network connection. Rename the model file to return to the Windows voice. The local response header `X-Vigil-Voice` reports `piper` or `windows`.

### Plan the day from saved tasks

Open **Live inbox → Daily briefing**. With no active tasks, **See an example** previews a fictional plan without saving anything. Otherwise, select a title to jump to its saved task. Choose **Edit** to mark it important or estimate 1–1,440 minutes of work. These preferences live in the local task database. Changing an estimate keeps an existing snooze. Changing the deadline clears it.

The [ranking rules](dashboard/src/plan.ts) run locally in the browser and update every 15 seconds while the view is open. The briefing shows the first three upcoming tasks, with an option to expand. Overdue and undated tasks need review. Snoozed tasks return at wake time. Completed and dismissed items stay out.

1. Subtract estimated work from each deadline to find the latest individual start. Use the deadline itself when no estimate is available.
2. Sort starts in the next hour by time. Then consider the rest of the local day, the remaining 24-hour window and later work. Within each of those groups, important items come first.
3. Compare this order with earliest deadline first. If deadline order reduces the largest estimated delay, use it instead. A warning shows the largest cumulative time deficit, including tasks beyond the top three.

For example, a 90-minute assessment is due in two hours and a 10-minute confirmation is due in 75 minutes. The assessment has the earlier individual start, but doing it first would miss the confirmation. Vigil puts the confirmation first. Starting within 20 minutes leaves enough time for both.

The whole-list start assumes uninterrupted work and appears only when all upcoming tasks have estimates and fit. Missing estimates contribute zero to the conflict calculation. Breaks and calendar events are excluded. This on-screen briefing requires no model, additional Gmail reads or scheduled notifications. It never changes the deadline alert policy.

### Personalize the briefing

In **Live inbox → Daily briefing**, choose **Give feedback** beside a saved task. Select **Preview my order** to see changes in position and the evidence behind them. **Show standard order** or a reload returns to the default ranking. With no active tasks, use **See an example** and mark the portfolio task **Useful now**. Close the example to discard practice ratings.

| Feedback | Effect in the preview |
| --- | --- |
| Useful now | Favor this item in its group. |
| Later | Lower its priority without snoozing it. |
| Irrelevant | Place it below Later without dismissing it. |
| Incorrect fact | Flag a possible error for manual correction and exclude the rating from learning. |

The [preference model](dashboard/src/preferences.ts) estimates how often you find a task useful now by action category. Each task contributes at most one current rating. For unrated work, fewer than two eligible examples give a neutral score. Otherwise the score is `(useful now + 1) / (eligible ratings + 2) - 0.5`. The extra counts soften small samples. Both Later and Irrelevant count as negative observations for similar tasks. Direct choices take precedence over inferred preferences. Completion, dismissal, snoozing and model outputs never generate ratings.

Reviews stay separate from dated work. A preference can reorder peers with equal importance in the same time group outside the urgent hour. The preview keeps the standard schedule when either ordering triggers deadline protection. It cannot change notification policy, task status or times.

**Privacy and control.** Ratings and their timestamps live in the same unencrypted local database as saved tasks. They are shared across this dashboard’s users and connected accounts. They remain after sign-out and completion. Changing a rating replaces the old one. Use **Clear feedback** on a saved task to remove it, including from history. **Forget** removes the task and its rating. Predictions are computed locally without sending votes to a model service. The preview is experimental. Compare it with the standard order on subsequent unrated tasks before drawing conclusions about quality.

### Monitor saved deadlines and a reviewed selection

In **Live inbox**, **Monitor saved tasks** starts quiet checks every five seconds, even while signed out. **Watch this selection** also checks Gmail immediately and every five minutes using the last preview's label, rolling time window and extraction method. New matches can enter that window. Stop watching before changing the selection. An unchanged set of message IDs skips body reads and inference. Preview decisions still reflect the last full scan. A change rebuilds the preview within the same message limits. If a check fails, review the previous preview and try a manual scan. A sixth matching message exceeds the local comparison limit.

**Enable desktop alerts** opts into generic Windows notifications. Deadline tasks qualify in the hour before the deadline. Personal reminders qualify at the requested time or the next eligible check, including after focus ends or monitoring resumes. Older pending personal reminders can therefore alert when desktop alerts are enabled. Review the list before enabling. Proposals alone never trigger alerts. **Focus 30 min** holds interruptions. Deadlines that pass during focus remain silent. The demo clock and demo pause controls have no effect here.

The [monitor](monitor.py) batches tasks eligible in the same check. SQLite reserves each task, deadline and snooze time before calling Windows PowerShell. The attempt and its outcome survive restarts until you forget the task. An edited deadline or new snooze can qualify again. A crash after reservation can lose a reminder. Vigil avoids repeating uncertain submissions. Windows settings can suppress a banner even after submission succeeds.

Checks continue with the tab closed while the local server runs and the machine is awake. **Stop monitoring** and **Pause Gmail** cancel automatic resume and stop both checks and alerts. **Clear preview** stops the watch and cancels automatic resume. Disconnecting clears the session. By default nothing resumes after shutdown.

### Remember Gmail and resume a watch on Windows

1. Before connecting, select **Remember Gmail** to request offline access with the same read-only permission. Vigil encrypts the refresh token, browser binding and local expiry with [Windows DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) in `%LOCALAPPDATA%\Vigil\connection.dpapi`. Processes running as your Windows user can decrypt it. Use a trusted machine and the same browser profile at `127.0.0.1`. Access tokens stay in server memory.
2. Vigil renews access when the server starts and shortly before expiry. **Renew access** tests it immediately. A temporary failure delays retries by a minute. Google can require a new sign-in. [External projects in Testing](https://developers.google.com/identity/protocols/oauth2#expiration) normally receive seven-day refresh tokens for Gmail. Vigil stops using its saved grant after 29 days and removes it on expiry or next launch. Local expiry does not revoke Google access.
3. To also restart monitoring, start the desired checks, review your alert choice and choose **Resume after restart**. This encrypts the current settings alongside the grant, including focus expiry and, for a watch, the label ID and name, account fingerprint, window and extraction method. A restart builds a fresh baseline without saving message IDs or previews. Local comparison still requires Ollama. **Disable resume** keeps the current session running. Changing the watch or desktop alert setting clears resume.
4. To forget the connection, choose **Disconnect**. If you lose the browser cookie or Windows cannot unlock the file, stop the server, remove the project's access in [Google Account connections](https://myaccount.google.com/connections) and remove only `connection.dpapi` from the Vigil data folder. Saved tasks and the Desktop OAuth client are separate.

### Optional launch at Windows sign-in

Run `.\.venv\Scripts\python startup.py status` in this checkout. Use `startup.py enable` with the same interpreter to register the current checkout's `pythonw.exe` and dashboard in the current user's Run key. Use `startup.py disable` before moving the checkout. This starts only the local dashboard on the next sign-in. It does not launch Ollama, change your Gmail consent or turn monitoring on. Build the dashboard first, keep the checkout trusted and run one server at a time. Reload the browser after restarting the server.

### Keep your decisions across restarts

In **Live inbox**, choose **Save task** or **Dismiss** on a reconciled group. Scanning alone saves nothing. A save uses the action name and parsed deadline. Estimated times stay in review. Use **Edit** for a more useful title or a corrected local deadline. **Snooze** hides a task from the active list until a future time before its deadline.

**Done** and **Dismiss** move tasks into **Completed and dismissed**. **Reopen** returns them to the active list. **Forget** removes a local decision and its source links after confirmation. A future scan can propose it again. Clear preview, disconnect and demo reset leave saved decisions intact.

The [local store](saved_tasks.py) is a separate, unencrypted SQLite file beside the desktop client, at `%LOCALAPPDATA%\Vigil\tasks.sqlite3` on Windows. Anyone with access to this local dashboard can see and edit the shared task list even while signed out. Use a trusted single-user machine. The temporary server uses disposable storage.

Vigil stores titles, action categories, states, UTC times, revisions, random task IDs and hashed source links. Loading labels also requests the Gmail profile address to distinguish accounts. A link matches an account, message and action across extraction methods. No raw Gmail IDs, sender addresses, email bodies or credentials are copied into the task database. Custom titles are stored as typed.

Repeated checks preserve corrections. Conflicting edits from stale tabs require a refresh. A partial source match prompts review. A new message with no matching source can produce a new suggestion even in a familiar thread. Completion inferred from email never overwrites a saved decision.

### Reconcile repeated requests and follow-ups

**Reconciled tasks** groups related requests separately for rules and Gemma. Use the source buttons to compare the original requests. **Later evidence** fetches the line behind a possible status change. The original proposal list remains available below the groups.

The [reconciler](reconciliation.py) uses message order, thread membership and application context. Across threads, it requires a matching sender domain and either a shared application reference or matching role wording within 30 days. Matching transcript instructions can indicate a repeat. Other actions require the same application reference and matching body text. Conflicting deadlines stay separate.

An explicit later acknowledgment can mark a task **Completed** in the preview. A weaker cross-thread match shows **Check completion**. Interview details with a time and rescheduling option can suggest **Likely booked**. A passed deadline alone never proves completion. Shared hiring platforms and repeated job titles can produce false matches. Review the sources before relying on a group.

Each check rebuilds groups from the selected messages. Changing the label or time range can exclude important follow-ups. This preview never changes Gmail, dismisses a saved reminder or schedules delivery. The [fictional cases](test_reconciliation.py) cover duplicates, distinct tasks, completion, ambiguity and reopened requests.

### Relative deadlines in the preview

The [live timing parser](live_deadlines.py) checks the original message after either extractor identifies a task. For example, “Finish the technical assessment within three days of receipt” adds 72 hours to the Gmail receipt time in UTC. Reloading the preview does not restart that clock. An explicit deadline already found by the date parser takes precedence.

For an interview booking request, “This invitation expires in two days” gives a duration without an explicit start. Vigil displays an estimated expiry from receipt and leaves the task in review. Estimates never enter the alert policy. Open the proposal to see the timing phrase and receipt time. Business days, conflicting windows and unsupported wording need manual review. These rules apply only to the Gmail preview.

### Compare rules with local Gemma

**Check messages** runs rules only. To opt into model processing, start a trusted local Ollama instance with `gemma4:12b` installed, select up to five messages and choose **Compare locally**. The server fetches each message once and runs both extractors on the same threads. Each thread gets paired rows. Open a row to verify the evidence. Model time includes validation and any cold start, excluding Gmail retrieval.

The adapter sends numbered body lines to `127.0.0.1:11434`. It replaces Gmail IDs with temporary numbers and masks common links and email addresses. Names and other private details may remain in the text. Keep prompt logging off. The model has no tools, mailbox credentials or delivery authority. The server checks the action and evidence line and derives dates from the original text. Unsupported dates stay in review.

The live prompt adds interview scheduling to the benchmark actions. Count proposals per thread, since multiple threads can describe the same obligation. An empty or oversized input (over 12,000 encoded bytes), invalid evidence or inference failure shows a failed review row. Rule fallback never earns model credit. If Ollama is unavailable at setup, the prior preview remains visible. The fictional benchmark keeps its original schema and prompts.

The clock starts at 7 PM EST on January 14, 2027. Upcoming mail stays hidden until the clock reaches its receipt time. The focus preview covers known reminders only. Clock steps visit scheduled checks and incoming email in order. Focus changes and resume also run eligible checks. There is no wall-clock polling in this mode.

SQLite stores the clock, revisions, scheduled checks, snoozes and history in `local-data/dashboard-demo.sqlite`. Use `--temporary` for a disposable session. Keep the demo database separate from live-clock CLI workers. Edits include the displayed revision and dashboard version. A stale tab refreshes on a conflict. Manual deadline corrections take priority over the simulated extension, with the newer email visible for review.

### Verify the dashboard

After building, run the Python suite and the browser tests with Chrome installed. Playwright starts an isolated server on port 18765 with a temporary database.

```powershell
.\.venv\Scripts\python -m unittest -q
npm --prefix dashboard test
```

## Run the offline prototype

Use Python 3.10+ with the standard library. No installation, account, network connection or API key is required.

```sh
python inbox_report.py
python inbox_report.py --case x029
python model_benchmark.py --compare
python model_benchmark.py
python model_benchmark.py --inspect h16
python worker.py demo
python benchmark.py
python replay.py
python vigil.py
python -m unittest -v
```

The commands above use fictional data and saved predictions. No model installation is needed to replay the comparison. An alert is a local decision. Nothing connects to a real inbox or sends notifications. The dashboard API tests skip when their optional dependencies are absent.

## Comparing seven local models on 134 emails

**Gemma 4 12B remains the default for live experiments.** With the updated date parser, it matched 107 of 110 fictional threads exactly. At a single simulated check, it caught all 38 expected alerts and added 2 unnecessary ones. The rules alone missed 16 and added 8. The scheduler still uses rules. No model writes to SQLite.

Run `python inbox_report.py --case x062` to see a 24-hour deadline that now triggers an alert. Compare `x055` for an ambiguous date that still needs review and `x029` for a missed extension. The [expanded evaluation](EVALUATION.md) covers the seven runs, scoring, hardware, limitations and live replay instructions.

## Earlier three-model comparison

Each model received the same numbered evidence lines and response schema. A second prompt added the six allowed action names to the instructions. The scores below replay the earlier proposals with the current date parser.

| Model | Original prompt, 20 threads | Explicit actions, same 20 | Explicit actions, 12 fresh threads | Extra tasks on fresh set | Median on fresh set |
| --- | ---: | ---: | ---: | ---: | ---: |
| Gemma 4 12B | 16/20 | 20/20 | 11/12 | 0 | 737 ms |
| Qwen 3.5 9B | 16/20 | 19/20 | 11/12 | 0 | 723 ms |
| Ministral 3 8B | 10/20 | 17/20 | 8/12 | 2 | 438 ms |

Each fraction counts exact threads, including evidence, changes and deadlines. Gemma handled one more of the original examples than Qwen and matched its score on the [fresh set](fixtures/selection-inbox.jsonl). Both flagged v08 for review when the recruiter withdrew a request with no earlier matching task in the thread. Ministral was faster but proposed work in response to an embedded instruction and a sender's own promise.

Run `python model_benchmark.py --compare` to revalidate [saved proposals](fixtures/model-comparison.json) against both sets offline. The initial 20-thread runs had different memory conditions. Use only the 12-thread column for timing comparisons. Those runs used one warm model at a time, with the same hardware and settings described below. A second pass on those 12 cases produced the same proposals. These small synthetic sets informed model selection and should not be reused to claim independent generalization.

## Original Qwen experiment

A recruiter asks for availability by 5:45 PM, then changes the deadline to 7 PM. At 5 PM the rules would interrupt the applicant. The model picked up the correction and the same policy chose the next briefing. Run `python model_benchmark.py --inspect h16` to see the two messages and the evidence behind each outcome.

The original saved run remains available with `python model_benchmark.py`. It preserves decisions from the old date parser. Its prompt relied on the output schema alone to list valid actions.

| Measure on 20 fictional threads | Rules | Qwen 3.5 9B with validation |
| --- | ---: | ---: |
| Correct proposed tasks | 11/11 | 12/12 |
| Tasks found | 11/16 | 12/16 |
| Explicit deadlines resolved | 10/15 | 11/15 |
| Entire thread correct | 14/20 | 15/20 |
| All policy outcomes correct per thread | 14/20 | 15/20 |
| Responses rejected by validation | — | 4/20 |
| Median extraction time | 0.023 ms | 764 ms |
| 95th percentile | 0.040 ms | 1,387 ms |

The [comparison](model_benchmark.py) uses [20 new threads](fixtures/heldout-inbox.jsonl) held apart from the 12 development examples. The [answer key](fixtures/heldout-labels.jsonl) stays out of both extractors. The policy checks each thread once at 17:00 UTC−05:00 on February 9, 2027, outside focus with a one-hour lead. Policy matches compare the complete action-to-decision map against the same policy applied to labeled facts. This measures extraction effects at one instant. The examples were authored for this project and have now been inspected. Use fresh threads for future claims.

### How to inspect a rejection

Run `python model_benchmark.py --inspect h19`. The model proposed a transcript task based on “List a manager and a teammate.” The [adapter](model_inbox.py) asks for numbered lines, an action from a fixed list and a request or cancellation. Python checks line order and action keywords, restores the exact text and source, and uses the same date parser as the rules. These checks cannot prove that every interpretation is correct.

One invalid proposal rejects the response for the whole thread. Rule candidates remain visible for review but earn no model credit and cannot trigger a model decision. Precision counts accepted proposals only. Rejections count against recall where tasks were missed and against thread and policy matches even on empty threads. In h17 the action was accepted but the shared parser missed the 24-hour timestamp, so the task went to review.

### Optional live run

With Ollama running locally and `gemma4:12b` installed, try one development thread or run the fresh set. The second command writes a new file and refuses to overwrite existing results. The last command uses the original Qwen configuration if installed.

```sh
python model_benchmark.py --thread t04
python model_benchmark.py --live --dataset selection --save comparison.local.json
python model_benchmark.py --live --model qwen3.5:9b --prompt original
```

Use `--model` with a tag from `python model_benchmark.py --help`. The default prompt is `explicit`. Without `--dataset selection`, a live comparison uses the original 20 threads. The adapter sends numbered fictional body lines to loopback port 11434. It has no tools, credentials or authority to update reminders. A failed single-thread request displays a review warning and rule candidates. A missing model stops a full live comparison.

The [initial run](fixtures/model-run.json) and [audit run](fixtures/model-audit.json) agreed on all events, review flags and decisions. The table uses the audit run, which also recorded rejected proposals and their token counts. The first run left those token counts at zero. Both used the same prompt, schema, seed 42 and temperature 0. The [offline tests](test_model.py) check the saved proposals and replay the decisions.

Measured on a Windows PC with a Core i7-12700K and Radeon RX 7800 XT, Python 3.14.6, Ollama 0.40.7 and model digest `56671c2ab938`. Times cover 20 sequential extractions per method, including local HTTP and validation for the model, excluding scoring and delivery. The model was already loaded. The 95th percentile is the 19th sorted observation. The audit run used 4,560 input and 598 output tokens with no metered API charges. Electricity and hardware costs were not measured.

## Durable reminders

Run `python worker.py demo` for a self-contained example in a temporary SQLite database. A coding assessment moves from 20:45 to 22:30. The one-hour warning moves from 19:45 to 21:30. After two database reopens and repeated imports there is one pending check, for revision 2. Canceling that revision leaves no assessment alert. A separate interview still triggers its own alert.

### Inspect the same timeline across processes

From PowerShell, use a fresh temporary file for each run. The file remains available for inspection.

```powershell
$db = Join-Path ([IO.Path]::GetTempPath()) ("vigil-" + [guid]::NewGuid() + ".sqlite")
python worker.py --db $db sync t07 --at 2027-01-14T19:00-05:00
python worker.py --db $db sync t07 --at 2027-01-14T19:30-05:00
python worker.py --db $db tick --at 2027-01-14T19:45-05:00
python worker.py --db $db status
python worker.py --db $db cancel "t07:complete assessment" 2
python worker.py --db $db tick --at 2027-01-14T21:30-05:00
python worker.py --db $db status
```

Both ticks should be quiet. The first status shows revision 2 with a check at 02:30 UTC the next day. The second shows a canceled task with no check. Skip the cancellation on a fresh run to see the alert instead.

### Worker controls

- `sync THREAD` imports the named fictional thread through the specified time. Run it again to load later messages. This is a manual import.
- `tick` evaluates pending checks once. Both `tick` and `sync` default to the system clock. Use an explicit offset with `--at` for simulations.
- `python worker.py --db $db run --interval 5` polls every five seconds using the system clock until Ctrl+C. Run it in a separate terminal. Use the same file path for controls and keep simulated timelines separate from live clock runs.
- `focus 2027-01-14T20:00-05:00` holds interruptions by default. Add `--allow-urgent` to permit alerts in the reminder window. `unfocus` ends focus early. `pause` and `resume` control check processing across restarts.
- `cancel TASK REVISION` and `complete TASK REVISION` reject stale revisions. Manual closure is final for that thread and action. `status` shows settings, tasks and decision history. Database times use UTC.

### What survives a restart

[The store](reminders.py) keeps task revisions, one pending check per task, settings and decisions. Revisions and replacement checks commit together. A replayed source ID cannot undo a newer deadline even if its receipt time changes. Only extracted facts and identifiers enter the database. Message bodies stay in the fictional fixtures.

The [worker](worker.py) takes a SQLite write lock before selecting due checks. It verifies the current revision, evaluates the policy and commits the decision with the check removal or reschedule. A unique index allows one alert per task and deadline. A crash before commit leaves the check pending. A crash after commit can prevent terminal output, so inspect the decision log. Expired and uncertain deadlines go to review.

The [recovery tests](test_reminders.py) cover separate processes, interrupted writes, competing workers and redelivered mail. These guarantees cover the local database only. The worker cannot wake a sleeping computer or guarantee an external notification.

## Inbox benchmark

`python benchmark.py` compares [rule-based extraction](inbox.py) from [12 fictional threads](fixtures/inbox.jsonl) with [separate labels](fixtures/labels.jsonl). Each result shows the predicted event, expected event, supporting line and any errors. Use `python benchmark.py --json` to reproduce the [saved results](fixtures/baseline.json).

| Development measure | Current rules | How to read it |
| --- | --- | --- |
| Task precision | 9/9 | Correct new tasks out of proposed new tasks |
| Task recall | 9/10 | Correct new tasks out of labeled new tasks |
| Explicit deadlines | 8/9 | Correct UTC instants out of all explicit deadline events, including the extension and missed requests |
| Exact threads | 11/12 | All events, changes, timestamps and source quotes match, with no extras |

Within a thread, [the scorer](benchmark.py) matches each event once by message ID, owner and action. Only openings count as new tasks. The two uncertain requests produced no invented times. These are development examples written alongside the rules. They cannot estimate performance on unseen mail.

### Follow a failure into the reminder policy

`python replay.py` runs [17 checks](fixtures/replay.jsonl) across nine threads. Each check rebuilds the active tasks using only messages received by that time. One mismatch remains.

- **t04** asks “Would you be able to send your availability…?” The rules recognize direct requests and miss the whole task. No reminder appears.
- **t10** asks for two things. The portfolio deadline of `2027-01-15 02:15 UTC` resolves to 21:15 EST the previous day. At 20:30 EST the policy alerts.
- **t07** shows a successful update. At 19:30 a new message extends the assessment. At 19:45 the old warning stays quiet. The new warning appears at 21:30.

The rule set assumes one task per action type per thread and one request per line. Message IDs suppress repeated delivery. A recognized new request for the same action replaces the earlier version. No external actions are available to message text.

### Deadline formats

The rules and model validator share [one parser](inbox.py). After “by” or “due” it recognizes full English month names with a year, `YYYY-MM-DD`, “today” and “tomorrow.” It accepts 12-hour times with AM or PM and two-digit 24-hour times with minutes. Each deadline requires UTC, EST or PST. These are fixed offsets with no daylight saving adjustment.

For relative days, Vigil converts the source email’s receipt time into the stated zone before applying the day change. Replaying a thread after midnight preserves the original interpretation. Missing zones, invalid dates and competing times go to review. Existing SQLite revisions keep their stored times when the same message is imported again.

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

Compare a labeled test conversation against the Gmail preview. Include an extension, an out-of-window cancellation and an unreadable attachment. Record how often changes would require correcting a saved deadline.

Use fictional fixtures only in this repository. Keep real messages, account credentials and personal databases outside the checkout.
