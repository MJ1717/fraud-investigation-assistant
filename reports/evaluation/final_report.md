# Plan 9 agent evaluation · November 30, 2026

**Release decision: hold.** The live agent passed 38 of 40 distinct held-out scenarios. Its first-proposal tool accuracy was 31/33 (93.9%), below the required 95%. The separate live browser journey also stopped on a two-host clarification.

## What we tested

We froze 40 development and 40 separate final scenarios with expected routes, evidence, history citations and clarification choices. Each arm ran each scenario once, with one two-host scenario per split run three times in independent chats. This produced 42 trials and 53 turns per arm per split. Raw JSONL includes every attempt and downstream follow-up, including failures. Development results did not change the application, scenario labels or repetitions.

Both arms used authenticated POST /api/chat, the same local classifiers, the same live relevance selector, and an isolated database cloned from demo-history-v1 for every trial. The fixed arm used the project's scripted fixture router, which supports a limited set of phrasings. Four trials ran concurrently. Timings include the public API path in FastAPI TestClient with warm classifiers. The separate Chrome run checks browser behavior. This setup measures local application performance.

| Final result | Live DSPy | Fixed router |
|---|---:|---:|
| Distinct scenarios passing all repetitions | 38/40 | 14/40 |
| Passing trials including repetitions | 40/42 | 14/42 |
| Correct first proposal on executable turns requiring a router | 31/33 | 15/38 |
| Correct actual tool dispatch on executable turns | 36/38 | 15/38 |
| Correct clarification or capabilities response | 15/15 | 5/15 |
| Median / p95 seconds per turn | 1.71 / 3.49 | 0.007 / 0.036 |
| Classifier calls / historical lookups | 32 / 50 | 39 / 38 |
| Turns with unexpected investigation or save count | 0 | 4 |
| Citations or numeric scores without a corresponding tool result | 0 | 0 |

The live app resolved five ordinal answers from stored choices without calling the router. These count in dispatch accuracy and are excluded from first-proposal accuracy. The fixed router often missed the preceding clarification, so the app needed a router proposal for all 38 executable turns in that arm. The fixed arm passed all 40 development scenarios, illustrating how strongly its performance depends on phrasing. Its final run made zero provider requests because its selected searches never triggered the relevance selector.

## Failures and evidence

- **F11, quoted message history.** The live agent retrieved the matching parcel-fee message and explained the shared action. It also searched the embedded URL's hostname and cited an additional historical warning. Both reports existed. Only message history was requested.
- **F26, prose with two URLs.** The agent checked both hostnames and their histories. It omitted the message classifier and message-history lookup. The missing message finding failed the display check as well.
- **Clarification stability.** The live final set handled all 15 clarification/capabilities turns. The identical development two-host scenario D37 passed twice in three trials; the failed clarification also spoiled the subsequent ordinal answer. D36, with no active host, separately received HTTP 503. The independent live Chrome walkthrough stopped on “Have we seen that host before?” with a retryable error. No retry was substituted for this result.
- **Seeded history.** Both parent-host decisions, the separately stored subdomain warning and the empty search were correctly retrieved on the named development checks. The prize typo returned the correct case at 91.3% similarity. For the “Never send a gift card” development query the opposite-action candidate cleared the similarity threshold but was omitted from the reply. The final paraphrase “Do not send” fell below the retrieval threshold. These exercise different stages.
- **Grounding.** The live final replies' cited IDs and displayed scores were present in the corresponding tool outputs. The excess citation in F11 shows why evidence grounding and respecting the user's requested scope are graded separately. The six seeded cases are fictional and carry demo attribution. Independent teammate review of free-text explanations remains pending.

## Application and model checks

The Python suite passed 70 tests and 39 subtests, with 36 skipped. The React production build and the simulated-provider Chrome walkthrough passed with both real classifiers and PostgreSQL. Regression coverage includes concurrent retries, missing checks, database restart, shared authentication, expiry, rate limits, lookup failures, persistence and case views. The separate live browser run did not reach its mixed-case and persistence steps during this evaluation.

The Gradio scoring callback and the API adapter agreed on hostname, score, decision and reasons on all three URLs in model-parity.json. Warm CPU adapter p95 across 30 calls was 0.157 ms for phishing and 8.63 ms for scam messages. These are local measurements over three examples per classifier.

The team's selected CharCNN validation log records a threshold of 0.6922301054, recall of 67.79% at approximately 1% FPR, and precision of 97.71%. The repository's D3 final test-set comparison is still a template. The README reports scam precision/recall of 98.82%/96.05% on email and 94.44%/95.77% on SMS at a threshold of 0.5. It also says the test datasets were inspected during development. These are team-reported figures. This evaluation verified the integration and did not rerun those classifier benchmarks.

## Budget and evidence files

The development and final comparisons used an estimated US$0.00950330 and US$0.00886858, respectively. The live browser check added US$0.00037850. Total for this evaluation was **US$0.01875038**, bringing the shared ledger to **US$0.028631775** of US$1. There were no outstanding reservations. The final live arm used 51 calls, 49,375 input tokens and 8,077 output tokens. All chat submissions had fresh request IDs. The ledger accounts for provider-side prompt cache discounts; it does not retain separate cached-token counts. Rates checked against the [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-6-luna).

development.json and final.json are the frozen scenario sheets. The corresponding results JSONL files contain raw router proposals, executed tools, scores, citations, replies, database deltas and per-turn latency. metrics.json contains the counts and evaluation_manifest.json identifies the exact local files and weights. To repeat using a fresh output path and a funded ledger, run the following from the repo root with PostgreSQL 16 server binaries on PATH:

```sh
apps/api/.venv/bin/python -m tests.evaluate_plan9 final --output /tmp/plan9-new-results.jsonl
```

Prioritize quoted-message history, mixed prose with multiple links, and ambiguous hostname follow-ups. Use fresh held-out prompts to verify any behavior-changing fix.
