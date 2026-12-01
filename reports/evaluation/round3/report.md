# Plan 9 · Hostname-history retest · November 30, 2026

**Actual tool execution passed at 38/38 (100%)** on fresh held-out turns, up from 36/38 (94.7%) on the previous set. A turn earned credit only when the authenticated chat endpoint executed every expected classifier and history lookup with the correct arguments, in order, with no extra calls. All 40 distinct final scenarios passed on their first run and every scheduled repetition.

| Held-out measure | Live Luna | Fixed router |
|---|---:|---:|
| Actual tool execution | 38/38 | 13/38 |
| First proposals with the required tools and evidence | 33/33 | 13/38 |
| Correct clarification or capabilities reply | 15/15 | 5/15 |
| Complete scenarios | 40/40 | 12/40 |
| Complete trials including repetitions | 42/42 | 12/42 |

Five of the 38 executable turns used the user's ordinal selection from a saved clarification. All five executed the requested lookup. The router passed all 33 turns that needed a model proposal. The live held-out run had zero HTTP errors, incorrect investigation or save counts, unsupported cited IDs or unsupported numeric scores.

## Regression evidence

- **Previously reported hostname.** “Previously reported hostname: www.parcel-notice.example” now queries phishing history once for `parcel-notice.example`. A short search label supplies the intent even without a question mark.
- **URL in a history question.** “Does the archive mention https://help.parcel-notice.example/hours?” now queries phishing history once for `help.parcel-notice.example`. The validator accepts a hostname derived from the submitted URL. Regression tests also cover case, the www prefix, port, path and query decoys, invented subdomains and altered URLs. Analysis continues to require the original URL.
- Both original prompts passed live tests that checked the executed lookup, its arguments, successful result and zero classifier calls. The live Chrome walkthrough passed through two-host clarification, refresh, selecting the second hostname, both classifiers and reopening a saved mixed case.

## Test conditions

Forty development scenarios and forty separate final scenarios were written and frozen before any live calls. Their turn texts were checked for exact duplicates against both earlier rounds and across splits. Each split included one two-host scenario run three times, for 42 trials and 53 turns per arm. Both arms used the same real classifiers, relevance selector, six seeded reports and disposable PostgreSQL 16 databases. Raw JSONL retains both arms' first attempts.

Development actual execution was 37/38. On R3D06 Luna selected the correct URL and history tool but repeated the action in the clarification-only `resume_route` field. The validator rejected that proposal. Before the final run, the prompt was updated to leave that field null on executable turns. A separate live replay of R3D06 passed. Its original failure remains in the development score. No final prompts were retried or used for tuning.

The final live arm made 33 classifier calls and 50 lookups. Median turn latency was 1.89 seconds and p95 was 4.16 seconds. Its 52 provider requests used 63,352 input tokens and 8,328 output tokens. The entire retest including supplemental verification cost an estimated US$0.015968, bringing the shared ledger to US$0.057276 of US$1 with all reservations settled. The model was GPT-6 Luna with medium reasoning. [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-6-luna)

The React production build passed. The offline suite passed 73 tests and 57 subtests, with 36 skipped. The result measures routing and execution on this labeled suite. Independent teammate review of explanations and the phishing classifier team's final comparison remain open under Plan 9.

[Final prompts](final.json) · [Final results](final-results.jsonl) · [Development results](development-results.jsonl) · [Metrics](metrics.json) · [Evaluation manifest](evaluation_manifest.json)
