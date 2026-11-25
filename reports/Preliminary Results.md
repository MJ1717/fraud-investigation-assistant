# Preliminary Results (Deliverable 2)

Team:  Phishing 
Track:  6

Export to `reports/Preliminary Results.pdf` and push both files. Every
number here comes from your validation set; the test set is still untouched.

## 1. Baseline

The simple model (D2.1): what it is and its validation score on your metric.

## 2. Main Model

What you built (D2.2), how it's trained, and how long a training run takes
in Colab.

## 3. Required Experiment

Your track's required experiment (D2.3): what you varied, and the result.

## 4. Results Table

One row per model, from the all-legitimate baseline up: metric, accuracy,
settings. Same numbers as `experiments/log.csv`.

## 5. Error Analysis

A handful of cases the main model gets wrong, and what they have in common.

## 6. Code

`predict()` in `src/predict.py` returns the contract and
`pytest tests/test_predict.py` passes (D2.6).

## 7. Next Steps

What you'll change before D3, in order of expected payoff.

## 8. Mentor Notes

What the second mentor session raised and what changed because of it.
