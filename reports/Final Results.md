# Final Results and Demo (Deliverable 3)

Team:  Phishing
Track:  6

Export to `reports/Final Results.pdf` and push both files. This is the one
report that uses the test set, once, for the comparison in section 3.

## 1. Decision Layer

We use two thresholds on the CharCNN's score: below 0.42 we open the
link, from 0.42 to 0.76 we warn, and at 0.76 or above we block.

We chose them on the validation set (`choose_thresholds()` in
`src/decision.py`). We tried about 5,000 warn/block pairs and kept the
one with the lowest total cost under our D1 cost table, while blocking at
most 1% of legitimate links (the track target) and warning or blocking at
most 5% (our cap, so warnings stay rare enough to be read). The result
is saved in `models/thresholds.json`, which `predict()` reads.

On validation, this costs $527,435, compared with $613,515 for the D2
model's single threshold: 14% less. The saving comes from warning on
borderline phishing links ($30) instead of opening them ($150).

## 2. In Plain Words

Every link gets a phishing score from 0 to 1 when someone clicks it.

- **Below 0.42: open.** The link opens normally and the user sees
  nothing.
- **From 0.42 to 0.76: warn.** The user sees a warning page saying the
  link may be phishing, and can go back or continue at their own risk.
- **0.76 or above: block.** The link does not open. The user is told it
  looks like phishing and can report it if they think it is a mistake.

## 3. Comparison on the Test Set

Baseline, main model and final system on the untouched test set: your
metric, and total cost under your cost table.

## 4. Demo

How to run `app.py`, with the public link if it's live, and what a user can
try.

## 5. README

The repository README explains what's in the repo and how to run it; say so
here and point to it.

## 6. Showcase

Your headline number against the baseline, as it appears on your fair slide
or poster.

## 7. Mentor Notes

What the last mentor session raised and what changed because of it.
