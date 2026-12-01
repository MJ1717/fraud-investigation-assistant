# Plan 9 routing retest · November 30, 2026

**The live router passed the 95% first-proposal gate.** It selected the correct tools and evidence on 32 of 33 held-out turns that needed a model proposal (97.0%). It handled all 15 general questions and clarifications correctly. The complete application dispatched the correct tools on 36 of 38 executable turns (94.7%). Two hostname-history requests still failed in the application, so release remains on hold.

| Held-out measure | Live Luna | Fixed router |
| --- | ---: | ---: |
| First proposals with correct tools and targets | 32/33 | 13/38 |
| Executable turns with correct actual dispatch | 36/38 | 13/38 |
| General questions and clarifications handled correctly | 15/15 | 5/15 |
| Distinct scenarios passing every repetition | 38/40 | 12/40 |
| Passing trials including repetitions | 40/42 | 12/42 |
| p95 turn latency | 3.52 s | 0.04 s |

## What changed and what passed

The routing prompt scopes message-history searches to the quoted body, including embedded links. Pasted prose containing links requests a message check and a check for each URL. A history question about “that host” identifies the phishing-history tool while leaving hostname selection to Python. Python can also recover a missing check when the model supplies a grounded host reference and the history action. Tests replayed the two previously failing proposal shapes with zero, one and two possible hosts.

All three original failures passed live. The quoted parcel message triggered only message history. The two-shop note triggered both classifiers. In Chrome, “Have we seen that host before?” showed the two hosts, the question survived a refresh, and “the second one” looked up only example.org. The remainder of the browser walkthrough also passed, including a mixed investigation and reopening its saved case.

## The two held-out failures

- **R2F03**. For “Previously reported hostname: www.parcel-notice.example”, Luna classified the entire line as a message to scan. The app returned a legitimate message score and created an unsaved investigation. Expected behavior was a hostname-history search with zero new investigations.
- **R2F06**. For “Does the archive mention https://help.parcel-notice.example/hours?”, Luna selected phishing history and returned the correct normalized hostname. The Python validator accepted the full submitted URL as evidence but rejected its hostname alone. Replaying the recorded proposal reproduced `ungrounded_phishing_target`. The user received HTTP 503. The existing grader credits the correct normalized target for tool selection and records the failed dispatch separately.

The remaining work is to recognize short hostname-history requests and accept a history hostname derived from an actual submitted URL while continuing to reject invented hosts. The next routing evaluation should use another untouched final set.

## Evaluation conditions

The development and final sets each contained 40 new scenarios. All turn prompts were checked against the previous round and the other split for exact duplicates. Both corpora were frozen before live calls, and the evaluated application stayed the same across splits. Each arm ran 42 trials and 53 turns per split, with three independent runs of the designated two-host scenario. Each trial used authenticated chat and its own PostgreSQL database cloned from the six-case demo seed. Both arms used the same two real classifiers. On development, live Luna passed all 40 scenarios and answered all 33 first proposals correctly.

Five final live ordinal answers resolved from stored choices without calling Luna. They count toward actual dispatch. The live held-out trials required zero missing-host-check repairs. The grader found zero cited IDs or displayed scores unsupported by actual tool results. The fixed arm's supported phrasing is narrower. This is a small, labeled scenario suite and independent human review of the explanations remains outstanding.

The final live arm made 52 provider calls, used 57,608 input and 7,755 output tokens, and had median latency of 1.75 seconds. The full rerun including supplemental live verification used an estimated US$0.012677, bringing the shared ledger to US$0.041308 of the US$1 cap. All reservations were metered. The configuration was GPT-6 Luna with medium reasoning. Rates were checked on November 30. [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-6-luna)

The offline suite passed 72 tests and 48 subtests, with 36 skipped. The React production build and live browser suite passed. This agent retest reuses the existing model handoff evidence. The phishing team's final classifier comparison and independent teammate review are still pending.

The frozen prompts, first-attempt JSONL results, counts and version hashes are in this directory. To reproduce with another output filename, run `apps/api/.venv/bin/python -m tests.evaluate_plan9 final --corpus-dir reports/evaluation/round2 --output /tmp/plan9-round2-repeat.jsonl` with PostgreSQL 16 on PATH and the shared ledger funded.
