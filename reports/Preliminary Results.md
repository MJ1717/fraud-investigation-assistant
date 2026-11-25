# Preliminary Results (Deliverable 2)

Team:  
Track:  

Export to `reports/Preliminary Results.pdf` and push both files. Every
number here comes from your validation set; the test set is still untouched.

## 1. Baseline

We implemented a scikit-learn logistic regression
baseline in `src/models.py` using hostname-only character
TF-IDF features (2–5 character n-grams, minimum document
frequency of 3, and up to 100,000 features). The model uses
C=10, the LBFGS solver, and a maximum of 1,000 iterations.
It achieved 67.78% validation phishing recall at FPR ≤ 1%,
compared with 0% for the all-legitimate baseline. Our best
CNN achieved 68.31%, an improvement of 0.53 percentage
points over logistic regression.

## 2. Main Model

We implemented a PyTorch character-level CNN using
64 × 39 one-hot encoded hostnames. The architecture comprises
three Conv1D layers (39→64→128→128 channels, kernel size 3),
ReLU activations, max pooling after the first convolution,
global max pooling, dropout (0.3), and a fully connected
classifier (128→64→1). Training uses AdamW (learning rate
0.001, weight decay 0.0001), unweighted BCEWithLogitsLoss,
and a batch size of 64.
Class imbalance is addressed at evaluation through the
recall-at-1%-FPR operating point rather than loss weighting.
We compared convolutional depth, pooling, classifier depth,
dropout, and embeddings using validation performance.
The reusable `train_char_cnn()` function implements early
stopping with patience 3 and restores the checkpoint with
the lowest validation loss. Training completed
8 epochs in
1.63 minutes on Colab (cuda).

## 3. Required Experiment

We compared a character-level CNN with a decision tree trained on eight handcrafted hostname features to investigate feature representation and generalization. The tree achieved its highest validation recall of 45.88% at depth 10. Beyond this depth, training recall increased while validation recall decreased, indicating overfitting. The CNN achieved 68.31% recall in our previous experiment, suggesting that learned character-level features capture phishing patterns more effectively.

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


---

![Character CNN vs Decision Tree](../experiments/cnn_vs_tree.png)
