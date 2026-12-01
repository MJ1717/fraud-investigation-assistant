# MAIS 202 Fall 2026 final project template

This is the repository every team starts from. It already has the data
loaders and the fixed test split for each track, the stubs you fill in for
the three deliverables, tests that check your metric against known answers,
a demo app that runs before you've trained anything, and the report
outlines. There is nothing to pull later: everything for D1, D2 and D3 is
here from the start.

The `VERSION` file says which version of the template you have. Every
notebook's setup cell prints it, and the changelog at the bottom of this
page says what changed when.

## Run the local investigation chat

Use Docker Compose, Python 3.11 and Node 24. Run these commands from the repository root. On a new checkout, copy the example settings and set a local database password in `.env` before starting PostgreSQL for the first time.

```sh
cp -n .env.example .env
python3 -m venv apps/api/.venv
apps/api/.venv/bin/python -m pip install -r apps/api/requirements.txt
npm --prefix apps/web ci
```

In the Git-ignored `.env`, set `DEMO_PASSCODE` to the team password and `SESSION_SECRET` to a separate random signing key (generate one with `openssl rand -hex 32`). Keep the signing key stable across restarts.

With Docker Desktop running, start PostgreSQL, FastAPI and React from one terminal.

```sh
./dev
```

Press **Ctrl+C** in that terminal to stop all three. PostgreSQL keeps its data in the project volume. If you previously started React and FastAPI in separate terminals, press Ctrl+C in each before switching to `./dev`. The launcher can reuse an already running project database.

Open [the local chat](http://localhost:5173) and sign in with the team password. Each browser stays signed in for seven days. All signed-in browsers can read and continue every run. **New run** starts a fresh chat when you send its first message. The selector lists runs by latest activity. Refreshing a selected run restores its messages. **Sign out** clears this browser’s login.

By default the chat opens in **Offline fixture mode**. It uses scripted routing and replies, the local scam-message and phishing models, and actual PostgreSQL report searches. No OpenAI key is required. For an existing installation, rerun the API requirements command above to install the model dependencies. On the first message check, the API downloads the pinned base model and tokenizer from Hugging Face and loads the team’s fine-tuned weights. Subsequent checks can use the local cache. The message label is `scam` or `legitimate`; a message containing a link can also receive a separate hostname finding.

To try a follow-up, submit `https://example.com https://example.org`. Compare the two current findings with the earlier reports underneath. Ask “Have we seen that host before?”, refresh the page, then answer “the second one”. The chat searches earlier reports for `example.org` and keeps all three turns in the shared run. The **Sample turns** menu lists other scripted examples.

The database reads the initial credentials from `.env` when it first creates the volume.

### Live routing with GPT-6 Luna

Set `OPENAI_API_KEY` in the Git-ignored project `.env`. Set `CHAT_MODE=live` and restart the dev server to use live routing in the shared chat. The signed-in page shows the active mode. Luna receives the current turn, active evidence and pending clarification. For spam history it also compares up to ten prior candidate bodies. PostgreSQL supplies historical findings, and the two local classifiers supply current message and hostname scores.

The local Milestone 4A verification budget is **US$1 across live calls**. The server reserves the maximum estimated charge before each request and records provider-reported tokens, elapsed time and estimated cost in `.local/plan7-live.sqlite3`. A call with unknown usage retains its reservation across retries and restarts. The calculation uses standard US text pricing for the configured model. [Model pricing](https://developers.openai.com/api/docs/models/gpt-6-luna)

To reproduce the evaluation, install the API and web dependencies above, build React with `npm --prefix apps/web run build`, and make PostgreSQL 16 server binaries and Chrome available locally. The runner starts a disposable database and uses the built site. It selects live mode for its own process.

```sh
apps/api/.venv/bin/python -m tests.verify_live_chat --simulate
# Use the configured project key for paid verification
apps/api/.venv/bin/python -m tests.verify_live_chat
```

### Saved case API

Choose **Saved cases** in the workspace to browse recent investigations. A case shows the original submission, the message and link findings, and earlier reports as recorded at the time. **Open original chat** takes you back to the conversation. You can also open a saved finding from **View check details** in chat. Case URLs can be shared with other signed-in teammates.

After signing in, `GET /api/cases` lists the latest 50 saved investigations in the shared workspace, newest first. `GET /api/cases/{case_id}` opens a saved investigation by its UUID and returns the original inputs and stored spam and phishing results, including recorded errors. A run can exist before any investigation is saved. An empty workspace returns `{"cases":[]}`.

### Demo history for agent testing

With the local project database running and initialized, run `apps/api/.venv/bin/python -m apps.api.db.seed_demo` once. Repeating the command preserves the same case IDs and save times. The six `demo-history-v1` cases are fictional development fixtures with supplied decisions. They appear as **Demo example** in Saved cases. Keep them separate from held-out classifier results.

Try these history questions in chat:

- “Have we seen parcel-notice.example before?” retrieves a warning and a block. The separate help subdomain has its own warning.
- `Have we seen a message like “claims yours free prize” before?` retrieves the prize candidate at 91.3% text similarity.
- “Have we seen unused.example before?” has no match in this fixture set.

### Route execution and related reports

Bind `apps.api.review_tools.ReviewTools(store, investigation_id)` to a server-issued investigation. The three agent-callable methods are:

| Tool | Behavior |
| --- | --- |
| `find_related_phishing_reports(hostname, limit=5)` | Find up to five earlier cases where that exact normalized hostname received a warning or block. |
| `find_related_spam_reports(text, limit=10)` | Find up to ten earlier flagged spam messages with at least 90% normalized edit similarity. |
| `save_case()` | Save the recorded checks and completed lookup snapshots under the investigation ID. |

Call `apps.api.route_executor.execute_route(decision, store=store, run_id=run_id, user_text=text, client_request_id=request_id)` with a validated router decision. Analysis records each classifier outcome immediately, captures one lookup per message body and distinct hostname, then applies the automatic save policy. Repeating the same analysis request reuses its committed findings and snapshots. History searches are read-only. Clarification returns the question and pending action for the chat handler.

The original turn stays in `messages.text`. The exact body selected for spam scoring and search lives in `investigations.spam_text`. Case listings derive a short preview from this body or the first hostname and its recorded outcome. Case detail exposes the classifier results and the `related_reports` snapshots.

The database setup enables PostgreSQL's `fuzzystrmatch` extension and indexes flagged spam lengths. The Python scorer uses RapidFuzz for messages over 255 normalized characters. Run the API dependency install command above when upgrading an existing checkout.

### Investigation storage

The Python storage layer is available in `apps.api.db.storage`. Call `migrate(dsn)` with a PostgreSQL connection string to initialize or migrate the five workspace tables. Use `InvestigationStore(dsn)` to create runs, append messages, and save or read shared investigations. Each chat turn has one row in `messages`. An analysis request also has one `investigations` row referencing its source message, and each completed spam or phishing result references that investigation. The launcher migrates older shared workspaces in place on startup, preserving chats, pending work, and saved case IDs. For a project database that still has the earlier private schema, start the Compose database and run `apps/api/.venv/bin/python -m apps.api.db.setup --reset-private` once. This discards old private runs, messages and case results before creating shared storage.

The storage acceptance tests start a temporary PostgreSQL 16 cluster, restart it with its data intact, then remove it. Install the test dependencies with `apps/api/.venv/bin/python -m pip install -r requirements-ci.txt`. With PostgreSQL 16 server binaries on your PATH, run this from the project root.

```bash
apps/api/.venv/bin/python -m unittest discover -v -s tests -p test_investigation_storage.py
```

## Start here

One person on the team clicks **Use this template** on GitHub, names the
repository after the team, and invites the rest of the team, your TPM, Ben
and Pierre as collaborators (usernames are on Slack). That same person
opens `config.py`, sets `TRACK` to your track number, and pushes. One team,
one repository.

Then, each of you:

1. Create a GitHub token and a Kaggle API token, and save them in Colab
   Secrets as `GITHUB_TOKEN`, `KAGGLE_USERNAME` and `KAGGLE_KEY`. Secrets
   belong to your Google account, not to the repository, so everyone does
   this once. Track 6 (Phishing links) doesn't need the Kaggle ones. Never
   paste a token into a notebook cell.
2. Open `notebooks/00_getting_started.ipynb` in Colab (File → Open notebook
   → GitHub tab → paste the repository URL) and run it. It takes about an
   hour and ends with your first commit.
3. Open your track's starter, `notebooks/starter_track<NN>_*.ipynb`, and
   run it from top to bottom. It downloads the data, loads it, prints the
   basic numbers and hands you the fixed test split. The cells marked
   `TODO D1.x` are where your work begins.

## What's where

```
config.py            TRACK (set it), SEED, paths. Nothing else to change.
notebooks/           00_getting_started, one starter per track, and your own notebooks
src/data.py          download, load and the fixed test split, every track  (provided; don't edit)
src/split.py         your validation split (D1.2), one function every teammate imports
src/features.py      your features (D1.4); one worked example is there
src/metrics.py       your track's metric (D1.5); stubs with the full definition in each docstring
src/models.py        the trivial baseline (provided); your models (D2.1, D2.2)
src/decision.py      the cost table format (provided); your costs (D1.6) and thresholds (D3.1)
src/predict.py       the predict() contract (provided); your wiring (D2.6)
app.py               the Gradio demo; runs on a placeholder until predict() works
tests/               test_metrics.py (your metric), test_leakage.py (the split), test_predict.py (the contract)
tests/fixtures/      tiny synthetic files the tests run on; no real data
experiments/log.csv  one row per model you train, starting with the baseline
reports/             the three report outlines, with the headings already in
models/              small saved weights and thresholds only
data/                ignored by Git; filled by the loaders
TEAM.md              one line per teammate, added as each person's first commit
```

The rule that keeps a team of four out of trouble: code goes in `src/` as
functions, and everyone works in their own notebook. Git can merge two
people's edits to a `.py` file line by line. It can't do that for a
`.ipynb`, so two people saving the same notebook costs an afternoon. Save
notebooks with File → Save a copy in GitHub, and push changes to `src/`
with git from a cell; the getting-started notebook shows the commands.

## Where each deliverable's work goes

| Deliverable | Code | Report |
|---|---|---|
| D1 Project Proposal | `src/split.py`, with `tests/test_leakage.py` green; `src/features.py`; `src/metrics.py` with its tests green; costs in `src/decision.py` | `reports/Project Proposal.md`, exported to PDF |
| D2 Preliminary Results | `src/models.py`; `predict()` in `src/predict.py`; rows in `experiments/log.csv` | `reports/Preliminary Results.md`, exported to PDF |
| D3 Final Results and Demo | thresholds in `src/decision.py`; `app.py` showing your system; this README rewritten for your project | `reports/Final Results.md`, exported to PDF |

## What changes at each stage

Some files are touched once, some keep evolving, and a few are frozen after
a deadline because the number they produce gets compared across
deliverables.

| File | D1 | D2 | D3 | After that |
|---|---|---|---|---|
| `config.py` | set `TRACK` once | | | never |
| `src/data.py` | | | | never (provided) |
| `src/split.py` | write `make_validation_split` (D1.2) | | | frozen: moving the split voids every number you've reported |
| `src/features.py` | three features (D1.4) | whatever the models need | | |
| `src/metrics.py` | the metric, tests green (D1.5) | | | frozen after D1 |
| `src/decision.py` | the costs (D1.6) | | `choose_thresholds` (D3.1) | |
| `src/models.py` | | baseline and main model (D2.1, D2.2) | | |
| `src/predict.py` | | wire the model in (D2.6) | wire the thresholds in (D3.1) | |
| `models/` | | small saved weights | `thresholds.json` | |
| `experiments/log.csv` | the baseline row (optional) | one row per run | | |
| `app.py` | | | title and examples (D3.4) | |
| `reports/` | Project Proposal | Preliminary Results | Final Results | |
| `README.md` | | | rewritten for your project (D3.5) | |
| `notebooks/` | exploration plots, in your own notebook | training runs | the final comparison | |

If a frozen thing has to change anyway, say so in the next report and
re-report the earlier numbers under the new version.

## Writing the report

The `.md` files in `reports/` are outlines, not where you write: the
headings, and a line under each on what goes there. Write the report
wherever your team writes (Google Docs is fine), keep the headings, export
it as PDF, and put the PDF in `reports/` under the exact name the
deliverable asks for. The easiest way to get a PDF into the repository is
GitHub's web interface: open the `reports/` folder, *Add file → Upload
files*, commit. Plot images go in `reports/figures/`, so they live with the
report.

`experiments/log.csv` gets one row per model you train. The header is the
format, and the first row to add is the trivial baseline on your
validation set, something like

```
2026-11-10,amira,always_legitimate,-,valid,recall_at_fpr_0.01,0.0,baseline from src/models.py
```

## Running the tests

From the repository root, `pytest -q`. From a Colab cell after the setup
cell, `!python -m pytest -q`. GitHub Actions runs the same thing on every
push and shows a tick or a cross next to the commit.

Reading the result:

- Everything skipped means `TRACK` is still `None` in `config.py`.
- The metric tests fail until D1.5 is done. That's expected; the message
  names the function to write and the case it got wrong.
  `pytest -q tests/test_metrics.py` runs just those.
- `test_predict.py` skips with "not wired yet (D2.6)" until your model is
  in `predict()`.
- `test_validation_split_does_not_leak` skips until `src/split.py` is
  written. When it passes, D1.2's checks pass.
- The other leakage tests check the split the template provides. If one of
  those fails, tell your TPM.

A red cross on a commit doesn't block anything. It's information.

## Files not to edit

`src/data.py`, everything in `tests/` (other than tests you add yourself),
`.github/workflows/tests.yml`, `VERSION`, and `config.py` beyond the
`TRACK` line. The same copies sit in all eight team repositories. If one of
them has a bug, the staff fix it once and push the fix to every repository
as a commit called something like "Template fix 2026-11-09". `git pull`
(the setup cell does it) and you have it. An edit of your own to one of
these files would be overwritten by that push, which is the reason not to
make one. If you think a file is wrong, tell your TPM, with the input and
the output you got.

When a starter notebook is fixed, only the original in `notebooks/` is
replaced. Your own copies aren't touched, so the announcement will say
which cell to update in them.

## The demo

```python
import app
app.demo.launch(share=True)
```

in a Colab cell after the setup cell gives you a public link that lasts as
long as the session. Until D2.6 it shows a placeholder decision. Once
`predict()` returns the contract, it shows your system, with no change to
`app.py`. For D3.4, edit the title and the example inputs at the top of
`app.py`.

## When something goes wrong

**"Colab Secret X is missing or not shared with this notebook."** Open the
key icon in the left sidebar. Either the secret isn't there, or its
*Notebook access* switch is off for this notebook.

**Kaggle download fails with 401 or 403.** The username or key is wrong, or
the Kaggle account isn't verified yet (Kaggle → Settings → verify with a
phone number). Regenerate the key, update the secret, restart the runtime.

**`git push` is rejected.** Someone pushed before you. `git pull`, then
push again. If the pull reports a conflict in a notebook, two people have
been editing the same `.ipynb`: keep one copy and rename the other.

**The session ran out of memory.** Don't just rerun the cell. Load fewer
columns, pass `nrows=` to the loader while you explore, or work on
`df.sample(...)`. Section 3 of the getting-started notebook has the
pattern.

**A token got committed.** Revoke it first (GitHub token settings, or
Kaggle → Settings → Expire API token), make a new one, update the secret.
Only then fix the notebook; deleting the cell doesn't delete it from the
history. Don't count on GitHub revoking it for you, which only happens in
public repositories.

## Changelog

- 2026-11-06: first release.


## Scam Message Detection

The scam classifier uses a pretrained DistilBERT model
fine-tuned on a combination of phishing emails and SMS messages.

### Usage

```python
from src.predict import predict_scam

result = predict_scam("Your account has been suspended.")
print(result)
```

The function returns:
- `score`: Scam classification score between 0 and 1.
- `label`: Either `scam` or `legitimate`.

The classification threshold is 0.5.

### Test Performance

| Metric | Email | SMS |
|---|---:|---:|
| Accuracy | 97.97% | 98.71% |
| Precision | 98.82% | 94.44% |
| Recall | 96.05% | 95.77% |
| F1 Score | 97.41% | 95.10% |

### Model Loading

The pretrained model is downloaded automatically from Hugging Face
on the first prediction. The fine-tuned parameters are stored in
`models/scam_weights.pth`.

The model runs on CPU and is cached for subsequent predictions.

### Limitations

- Primarily evaluated on English messages.
- Messages are truncated to 512 tokens.
- Scores are not calibrated fraud probabilities.
- Ambiguous messages may require additional context.
- Test datasets were inspected during model development.
- Dataset performance does not guarantee real-world performance.
