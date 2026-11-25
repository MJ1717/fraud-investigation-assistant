# Preliminary Results (Deliverable 2)

Team:  
Track:  

Export to `reports/Preliminary Results.pdf` and push both files. Every
number here comes from your validation set; the test set is still untouched.

## 1. Baseline

We implemented scikit-learn logistic regression in
`src/models.py` using hostname-only character TF-IDF features
(2–5 character n-grams, minimum document frequency 3,
maximum 100,000 features). With C=10, LBFGS and 1,000 maximum
iterations, it achieved 67.78% validation recall at FPR ≤ 1%,
compared with 0% for the all-legitimate baseline.
The final CNN achieved 67.79%, marginally outperforming
logistic regression, although the difference is negligible.

## 2. Main Model

Our PyTorch character CNN processes 64 × 39 one-hot
encoded hostnames through three Conv1D layers
(39→64→128→128 channels, kernel size 3), ReLU, max pooling,
global max pooling, dropout (0.3), and a classifier
(128→64→1). Architecture selection was based on validation
experiments varying convolutional depth, pooling, classifier
depth, dropout and embeddings. Training uses AdamW
(lr=0.001, weight decay=0.0001), BCEWithLogitsLoss and
batch size 64. To address class imbalance, we compared
unweighted loss against positive class weighting based on
training class frequencies. The unweighted model achieved
67.79% recall versus 67.56% for the weighted model at
FPR ≤ 1%, so we retained the unweighted model.
The reusable train_char_cnn() function uses early stopping
with patience 3, stopping at epoch 8 and restoring epoch 5.
Training took 97.73 seconds on Colab CUDA.

## 3. Required Experiment

We compared the CNN against a decision tree using
eight handcrafted hostname features to investigate feature
representation and generalization. The tree achieved its
highest validation recall of 45.88% at depth 10.
Beyond this depth, training recall increased while
validation recall decreased, indicating overfitting.
The final CNN achieved 67.79% recall at FPR ≤ 1%,
outperforming the tree by 21.91 percentage points.
This suggests that learned character representations
capture more useful phishing patterns than our handcrafted
features.

## 4. Results Table

All results were obtained on the validation set
at operating points satisfying FPR ≤ 1%.
The test set remains untouched.

| Model               | Settings                        | Recall   | Precision   | FPR    | Accuracy   |
|:--------------------|:--------------------------------|:---------|:------------|:-------|:-----------|
| All legitimate      | Always predicts legitimate      | 0.00%    | 0.00%       | 0.000% | 61.54%     |
| Logistic regression | TF-IDF (2-5), C=10              | 67.78%   | 97.70%      | 0.999% | 86.99%     |
| Decision tree       | Depth=10, balanced              | 45.88%   | 96.68%      | 0.984% | 78.58%     |
| CharCNN             | 3 conv, dropout=0.3, unweighted | 67.79%   | 97.71%      | 0.994% | 87.00%     |
| Weighted CharCNN    | 3 conv, dropout=0.3, weighted   | 67.56%   | 97.69%      | 0.999% | 86.91%     |

The selected CNN performs comparably to logistic regression
and substantially outperforms the decision tree.
Class weighting did not improve the primary metric.

**Previous architecture experiments**

| Model            | Settings                              | Recall   |
|:-----------------|:--------------------------------------|:---------|
| Original CharCNN | 2 conv, one-hot                       | 67.90%   |
| CharCNN          | 3 conv only                           | 68.01%   |
| CharCNN          | 2-layer classifier only               | 68.08%   |
| CharCNN          | Dropout + 2-layer classifier          | 67.86%   |
| CharCNN          | Global average pooling                | 66.80%   |
| CharCNN          | 3 conv + dropout + 2-layer classifier | 68.31%   |
| Embedding CNN    | 2 conv, 5 epochs                      | 67.10%   |
| Embedding CNN    | 2 conv, 15 epochs                     | 67.09%   |
| Embedding CNN    | 3 conv                                | 66.85%   |
| Embedding CNN    | 3 conv + dropout + 2-layer classifier | 67.47%   |

The previous best CNN achieved 68.31% recall.
The final early-stopped CNN achieved 67.79%.
Historical experiments are reported using their
recorded recall values.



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
