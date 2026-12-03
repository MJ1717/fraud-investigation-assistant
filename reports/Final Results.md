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

We ran the test set once, after the model, thresholds and cost table were
final (`notebooks/d3_test_eval.ipynb`; results in
`experiments/d3_test_comparison.csv`). Track 6 has no existing rule, so
there are three rows. Recall at FPR ≤ 1% is 68.3% on test (67.8% on
validation) for both CNN rows.

| System (test set) | Phishing blocked | Phishing warned or blocked | Legit blocked (FP) | Legit warned or blocked (FP) | Total cost |
| --- | --- | --- | --- | --- | --- |
| Do nothing (open all) | 0% | 0% | 0 (0%) | 0 (0%) | $1,895,550 |
| D2 CNN, block at 0.69 | 68.4% | 68.4% | 206 (1.02%) | 206 (1.02%) | $602,040 |
| Decision layer (warn 0.42, block 0.76) | 67.1% | 74.2% | 158 (0.78%) | 897 (4.44%) | $519,139 |

Test matches validation. The decision layer costs 13.8% less than the D2
model on test (14.0% on validation) and 73% less than doing nothing. It
stays inside both caps: 0.78% of legitimate links blocked (target ≤ 1%)
and 4.44% warned or blocked (cap ≤ 5%), against 0.74% and 4.25% on
validation. The D2 single threshold slightly overshoots the 1% target on
test (1.02%, 206 links instead of about 202), because its threshold sat
right at 1% on validation and a fresh sample varies a little. The decision
layer's block threshold has more margin, so it does not.

Speed: scoring one link with `predict()` takes 0.61 ms at the median and
0.77 ms at the 95th percentile (300 validation links, CPU).

## 4. Demo

How to run `app.py`, with the public link if it's live, and what a user can
try.
Link: https://fraud-investigation-assistant.onrender.com/

## 5. README

The repository README explains what's in the repo and how to run it; say so
here and point to it. Refer to README.md.

## 6. Showcase

Your headline number against the baseline, as it appears on your fair slide
or poster.

## 7. Mentor Notes

Nothing changed since the model outperforms the decision tree.
