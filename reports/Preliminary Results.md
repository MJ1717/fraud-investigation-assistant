# Preliminary Results (Deliverable 2)

Team:  Phishing 
Track:  6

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

Five false negatives and five false positives were
randomly sampled from the validation set at the selected
threshold of 0.692230.

**False negatives:** All five misclassified phishing hostnames
contain no digits, hyphens or subdomains. Several contain
recognizable words, making them resemble legitimate domains.
This suggests that the model struggles to identify phishing
hostnames without suspicious lexical characteristics.

**False positives:** Some misclassified legitimate hostnames
are longer and contain hyphens and subdomains, while others
contain unusual character sequences. The model may associate
these characteristics with phishing.

These observations do not explain every misclassification
and are based on a limited sample. Further interpretability
experiments are needed to establish which character patterns
influence the model's predictions. These results highlight
the limitations of hostname-only phishing detection.

| hostname                      | error_type     |   score |   length |   digit_count |   hyphen_count |   subdomain_count |
|:------------------------------|:---------------|--------:|---------:|--------------:|---------------:|------------------:|
| top.tc                        | False negative |  0.3459 |        6 |             0 |              0 |                 0 |
| mayojars.com                  | False negative |  0.1223 |       12 |             0 |              0 |                 0 |
| prokatka.ru                   | False negative |  0.4896 |       11 |             0 |              0 |                 0 |
| carolyngowercoaching.com      | False negative |  0.162  |       24 |             0 |              0 |                 0 |
| exoduscoin.org                | False negative |  0.1615 |       14 |             0 |              0 |                 0 |
| hamelin.store                 | False positive |  0.7443 |       13 |             0 |              0 |                 0 |
| crystals.saint-gobain.com     | False positive |  0.9006 |       25 |             0 |              1 |                 1 |
| xxx3gp.mobi                   | False positive |  0.9423 |       11 |             1 |              0 |                 0 |
| snapshot.parabon-nanolabs.com | False positive |  0.8982 |       29 |             0 |              1 |                 1 |
| opendesk.cc                   | False positive |  0.762  |       11 |             0 |              0 |                 0 |

## 6. Code

The predict() function in src/predict.py accepts a raw
URL, extracts and encodes its hostname, loads the saved CNN
checkpoint and returns a phishing score, decision, reasons
and hostname according to the required contract.
Model weights are stored in models/best_char_cnn.pth.
Inference does not require retraining.

The current decision policy uses the validation-selected
threshold of 0.692230, achieving 67.79% phishing recall
at 0.994% FPR on the validation set. The model returns
block for scores at or above the threshold and open
otherwise. Cost-based threshold optimization and the
intermediate warn decision are deferred to D3.

The prediction contract tests and full pytest suite pass.

## 7. Next Steps

**Planned, most promising first:**

1. **Separate the CNN from the baseline.** The CNN (67.79%) and
   logistic regression (67.78%) are effectively tied, likely
   because 2–5 character n-grams already capture the short
   patterns a kernel-3 CNN learns. We will sweep kernel size so
   the CNN can see longer patterns, restore the best architecture
   (68.31%), and try averaging CNN and logistic regression scores.
2. **Measure scoring time.** Report p95 latency per link, our
   second metric, before choosing between CNN and logistic
   regression.

**Not trying:**

- **Full-URL or path features:** the dataset keeps only hostnames
  because legitimate URLs are all bare homepages, so path features
  would learn formatting, not phishing.
- **Redirect chain depth:** proposed in D1, but hostname-only data
  has no redirect information.
- **Class weighting:** tested; it lowered recall (67.56% vs 67.79%).
- **Larger CNNs:** architecture changes moved recall by at most about
  1.5 points, and bigger models would slow scoring.

## 8. Mentor Notes

The main points are that redirect link changes would be slow to detect since the pages have loading time.
The change in our approach is to only focus on the URL pattern as it is faster and more efficient. 


---

![Character CNN vs Decision Tree](../experiments/cnn_vs_tree.png)
