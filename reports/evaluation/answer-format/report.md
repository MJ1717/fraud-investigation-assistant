# Answer format regression and Render capacity check · November 30, 2026

## Application tests

The Python suite passed 78 tests and 57 subtests. Of 36 skips, 35 cover other coursework tracks and one requires a time column that Track 6 does not have. The React production build passed. The Gradio phishing callback and chat adapter agreed with the stored reference on all three parity URLs.

The scripted-provider and live-provider Chrome journeys both completed with the real classifiers and PostgreSQL. They checked the caution text, disclosures of scores in check details, mixed findings, refresh, and saved cases. The full live verification command also checks 18 individual routing examples. One of those asked for clarification about an already-quoted prize message, so the overall command returned a failure. A separate live replay routed it correctly.

## Plan 9 results

This regression run reused the frozen round 3 prompts and labels. Both splits ran with the same current code and the revised finding-wording assertions. The two splits ran concurrently, each with its own disposable PostgreSQL cluster and four workers. Every scheduled trial and failure is retained.

| Measure | Live development | Live final | Fixed final |
|---|---:|---:|---:|
| Correct executed tools and arguments | 38/38 | 37/38 | 13/38 |
| First proposals with required tools and evidence | 33/33 | 32/33 | 13/38 |
| Correct clarification or general reply | 15/15 | 15/15 | 5/15 |
| Complete distinct scenarios | 40/40 | 39/40 | 12/40 |

R3F05 requested saved cases for two explicit hostnames. The provider returned an invalid answer and the app responded with HTTP 503. A separate replay searched both hosts successfully. Neither replay replaces the first-attempt result. Every completed live analysis response passed the revised wording checks. The final live arm had p95 latency of 2.84 seconds. Total estimated OpenAI cost for the rerun and supplemental checks was US$0.0130.

[Development records](development-results.jsonl) · [Final records](final-results.jsonl) · [Metrics](metrics.json) · [Frozen prompts](../round3/final.json)

## Render sizing

The capacity test ran the current API imports and both local classifier adapters on Linux x86-64 in Docker Desktop on an Apple Silicon Mac. The image used Python 3.12.14, CPU PyTorch 2.15.0, Transformers 5.22.1 and DSPy 3.5.0. Model files were already downloaded, networking was disabled, and each container's combined memory-plus-swap allowance equaled its RAM limit. These are local capacity measurements. The browser and database tests ran separately.

At the free-tier settings of 512 MiB / 0.1 CPU with swap disabled, both weight files were confirmed present at startup. API imports took 154.6 seconds under local x86 emulation. The phishing classifier returned open for example.org. Linux killed the process during its first scam check. Docker reported exit 137 and OOMKilled=true. An earlier attempt had stopped at a missing model mount; the verified run used pre-staged weights to remove that setup issue.

On the 2 GiB / 1 CPU control, FastAPI imported successfully, phishing returned open, and the scam classifier returned both scam and legitimate on the respective samples. Peak cgroup usage reached 843,431,936 bytes (804.4 MiB). With the same CPU allocation and 512 MiB of RAM, phishing still completed; the first scam check was killed by the Linux OOM killer (exit 137). This isolates the memory constraint from CPU speed.

Render lists 512 MB for both Free (0.1 CPU) and the $7 tier (0.5 CPU). The 2 GB tier is $25/month. Free PostgreSQL expires 30 days after creation. [Render compute](https://render.com/docs/compute-plans) · [Paid instance pricing](https://render.com/hosting/docker) · [Free PostgreSQL limits](https://render.com/docs/free)
