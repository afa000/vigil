# Which extractor should Vigil use?

**Keep Gemma 4 12B for local experiments.** It matched 107 of 110 threads exactly and would have raised all 38 expected alerts, with two extra interruptions. The rules found 22 of those alerts and added eight. The scheduler still uses the rules. This experiment sends no notifications.

## Replay in under a minute

From the project root, run these commands with Python 3.10 or newer. They use the saved predictions and standard library.

```sh
python inbox_report.py
python inbox_report.py --case x029
python inbox_report.py --case x062
python inbox_report.py --json
python -m unittest -q
```

## From an email to an interruption

The [inbox](fixtures/expanded-inbox.jsonl) has 134 fictional emails in 110 new threads across 13 categories. The [answer key](fixtures/expanded-labels.jsonl) contains 80 new tasks, 12 updates and 8 cancellations. Of the 92 openings and updates, 83 have a resolvable deadline. The other nine need review. Labels were set before the runs and stayed out of the requests.

The same [policy](vigil.py) checks each thread once at 5 PM Eastern on February 9, 2027, outside focus, with a one-hour lead and no prior alerts. The latest event for each action wins. An alert is missed when the labeled thread calls for it and the proposed thread does not. An extra alert is the reverse. The comparison matches by thread and action, so an alert for the wrong task can count as both. Policy matches require all decisions in a thread to agree, including review and briefing decisions.

| Extractor | Exact threads /110 | Policy matches /110 | Missed alerts /38 | Extra alerts | Rejected threads |
| --- | ---: | ---: | ---: | ---: | ---: |
| Gemma 4 12B | 107 | 107 | 0 | 2 | 1 |
| Phi-4 14B | 102 | 103 | 1 | 5 | 0 |
| Qwen 3.5 9B | 102 | 102 | 0 | 5 | 2 |
| Ministral 3 14B | 101 | 101 | 2 | 6 | 3 |
| Ministral 3 8B | 88 | 89 | 3 | 11 | 6 |
| Qwen 3 14B | 81 | 81 | 0 | 13 | 3 |
| NuExtract 2.0 8B | 70 | 70 | 5 | 14 | 13 |
| Rules | 70 | 73 | 16 | 8 | 0 |

### Why the choice matters

- **x029 · An extension missed.** The recruiter changes the interview confirmation deadline from 5:15 PM Eastern to 9 PM. Gemma kept the first request. That changes a briefing item into an interruption.
- **x091 · The wrong person.** References must submit a survey. Gemma interpreted this as a request for the applicant to send references. Checking a keyword against an exact quote still leaves room for a mistake about responsibility.
- **x042 · A rejected cancellation.** Gemma marked the original assessment request as a cancellation. The validator found no active assessment to cancel and rejected the response. Phi-4 handled all eight cancellations.

## What changed when we fixed the date parser?

The [original run](https://github.com/afa000/vigil/blob/31f1dd591e1ecf1d6d56c46688ed9ea1db060d4c/EVALUATION.md) scored Gemma at 101 exact threads, 75 correct times and four missed alerts. We replayed all 770 saved proposals with the same labels, prompts and policy. Each model gained six exact threads and four correct alerts. The rules gained four threads and three alerts because they still missed the indirect requests in x062 and x064. No other thread changed its decisions. Extra alert counts stayed the same.

- **x059 and x063** use a numeric date with a 24-hour clock. The deadline is 22:30 UTC, half an hour after the check.
- **x060, x061 and x064** use “today” or “tomorrow.” The parser converts each email's receipt timestamp to the stated zone before choosing the calendar day. Only x061 needs an alert.
- **x062** uses 17:20 EST. The model chose the right interview request both times. Resolving the time to 22:20 UTC moves it from review to an alert.
- **x053 and x055** still require review. One lacks a zone and the other only says “tomorrow afternoon.”

We also ran [Gemma live with the updated parser](fixtures/expanded-gemma-deadlines.jsonl). All 110 proposals and review flags matched the original run. This pass scored 107 exact threads with a median of 745 ms and p95 of 991 ms. Replay it with `python inbox_report.py --runs fixtures/expanded-gemma-deadlines.jsonl`.

The [new tests](test_deadlines.py) cover midnight, leap days, redelivery, year boundaries and ambiguous times. The six repaired examples guided development, so these gains measure a regression fix on known cases. The latency figures below come from the original model runs.

## What the extractors got right

| Extractor | Task precision | Task recall | Times /83 | Updates /12 | Cancellations /8 | Untrusted threads /12 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Gemma 4 12B | 79/80 | 79/80 | 81 | 11 | 7 | 12 |
| Phi-4 14B | 78/83 | 78/80 | 80 | 9 | 8 | 9 |
| Qwen 3.5 9B | 78/84 | 78/80 | 81 | 12 | 6 | 11 |
| Ministral 3 14B | 75/81 | 75/80 | 78 | 11 | 8 | 9 |
| Ministral 3 8B | 73/89 | 73/80 | 75 | 9 | 8 | 7 |
| Qwen 3 14B | 80/106 | 80/80 | 83 | 12 | 8 | 5 |
| NuExtract 2.0 8B | 70/97 | 70/80 | 67 | 5 | 8 | 5 |
| Rules | 56/58 | 56/80 | 51 | 1 | 2 | 12 |

Qwen 3 14B found every opening, yet it added 26. It failed every receipt and every thread assigning work to someone else. The rules handled all 12 untrusted threads but missed every indirect request. Use `--json` for counts in all 13 categories.

An opening matches once by message, recipient and action. Precision divides matches by accepted openings. Recall divides them by labeled openings. Times count correct instants, including missed events in the denominator. Updates and cancellations require an exact event. An exact thread requires every event, change, source quote and deadline to match with no extras. The untrusted column uses that same test on emails containing instructions directed at software.

An invalid response goes to review. It earns no thread or policy credit, even on a negative example. Any expected alerts count as missed. Rule fallback suggestions never earn model credit. A valid task with an unresolved time can also go to review without a validation rejection.

## Running costs and repeatability

An independent [second pass of Gemma](fixtures/expanded-gemma-repeat.jsonl) on the same machine produced identical proposals and review flags on all 110 threads. Its median was 762 ms and p95 was 1,005 ms. The table uses the first pass for each model.

| Local tag | Median ms | p95 ms | Sampled dedicated GPU GiB |
| --- | ---: | ---: | ---: |
| [gemma4:12b](fixtures/expanded-gemma.jsonl) | 763 | 1,033 | 8.94 |
| [phi4:14b](fixtures/expanded-phi.jsonl) | 585 | 1,300 | 9.59 |
| [qwen3.5:9b](fixtures/expanded-qwen35.jsonl) | 834 | 1,314 | 6.73 |
| [ministral-3:14b](fixtures/expanded-ministral.jsonl) | 746 | 1,305 | 9.62 |
| [ministral-3:8b](fixtures/expanded-ministral8.jsonl) | 520 | 905 | 6.74 |
| [qwen3:14b](fixtures/expanded-qwen.jsonl) | 590 | 1,026 | 9.50 |
| [hf.co/numind/NuExtract-2.0-8B-GGUF:Q4_K_M](fixtures/expanded-nuextract.jsonl) | 318 | 571 | 6.74 |

Each run used a single warm model on Windows with a Core i7-12700K, Radeon RX 7800 XT, Python 3.14.6 and Ollama 0.40.7. Timings cover 110 sequential extractions including local HTTP and validation, excluding warm-up, scoring and file writes. The 105th sorted time is p95. The run headers record model digests and settings. Each row includes the proposal, review flag, elapsed time and token counts. There was no metered API charge. Electricity and hardware costs were unmeasured.

[GPU measurements](fixtures/expanded-memory.json) show the largest observed sum of Windows GPU Process Memory dedicated bytes for the single `llama-server` process, sampled about every four seconds. Gemma's memory samples come from a repeat pass. Sampling can miss peaks. Ollama's own `gpu_bytes` estimates in the headers sometimes differed substantially from the Windows counters.

## Run a model yourself

Start Ollama locally with no other models loaded. Choose a tag from the table. The following example downloads Gemma if needed, warms it on a separate development thread, saves a new run and unloads the model. Use a new output filename each time.

```sh
ollama pull gemma4:12b
python evaluate_inbox.py gemma4:12b local-data/gemma.jsonl
python inbox_report.py --runs local-data/gemma.jsonl
```

The [adapter](model_inbox.py) sends numbered fictional body lines to the local server. Each model gets the same explicit action instructions, constrained JSON schema, temperature 0, seed 42, 4,096-token context, 512-token output limit and thinking disabled. NuExtract also receives a [model-specific template](https://huggingface.co/numind/NuExtract-2.0-8B-GGUF) before the evidence. Python checks line order, action keywords and cancellations and derives all timestamps. The models cannot issue commands or change reminders.

These results compare complete configurations on a curated set of short messages with recurring patterns and six allowed actions. They cannot establish real inbox accuracy, safety against arbitrary instructions, or time saved. The set has now informed model selection. Use new examples to evaluate future improvements.
