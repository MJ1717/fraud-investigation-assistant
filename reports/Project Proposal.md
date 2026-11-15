# Project Proposal (Deliverable 1)

Team:  Phishing Links
Track:  6

Write under each heading, keep the whole thing to one page, then export to
`reports/Project Proposal.pdf` and push both files. The deliverable document
says what each part needs; the one-line reminders here are just that.

## 1. Problem Statement

Every time a link is navigated, we assign the probability of that the URL is malicious.
The elemets used to detect the risk is the lexical structure of the URL, the number of subdomains and the redirect chain depth.
If the score meets a certain threshold, the access to the link is immediately blocked and is reviewed to check edge cases and false positives.

## 2. Data and Splitting

We use the PhiUSIIL dataset, cleaned to 219,036 unique hostnames (38.5% phishing).
The starter's stratified 15% test set stays untouched until D3, and
`make_validation_split()` takes a stratified 15% of the rest for validation:
train 153,324 / validation 32,856 / test 32,856. Leakage check: no hostname
appears in more than one split (`pytest tests/test_leakage.py` passes); there are
no timestamps, so the time-order check doesn't apply.

## 3. Exploratory Data Analysis

![Class distribution](figures/class_distribution.png)

Of 153,324 training hostnames, 38.5% are phishing, so an "always legitimate" model gets 61.5% accuracy while catching 0% of phishing links.

![Hostname patterns](figures/hostname_patterns.png)

Phishing hostnames are longer than legitimate ones (median 20 vs 15 characters, with a long tail past 30), so hostname length should help separate the classes.

## 4. Features or Representation

In the hostname method, it keeps very letter of the URL in order and the end such as `.com`. What it throws away is the upper case letters (as URLs are not case sensitive), the prefix `https://` or `http://` and the leading `www.` .

For the subdomain count feature, it helps to detect phishing links that put trusted brand at the start of the URL. But the actual website is in the subdomain. A trusted site normally has lss than 2 subdomains, so a website with more than 2 raises some red flags. It can't see the future since it can only read the URL text.
For the ip address feature, legitimate sites always have a domain name. A site with a raw ip address raises red flags. It cannot see the future since it nly reads the URL text.
For the redirect chain feature, the attacker often hide the final page with multiple redirects. A normal site normally has 0-2 redirects, so having more than 2 raises some red flags. The fixed threshold is capped at 10 redirects. It cannot see the future since the redirects are recorded while the link is opening.

## 5. Evaluation Metric

Your track's metric is in `src/metrics.py` and `pytest tests/test_metrics.py`
passes. The all-legitimate baseline's metric and its accuracy on your
validation set, side by side, and what the gap says.

## 6. Cost of Errors

The costs in `src/decision.py`, each with a sentence behind it.

## 7. Mentor Feedback

Our approach was to simultaneously detect phishing links and spam messages by implementing an AI agent. The mentor's feedback was to only focus on detecting phishing links. As for the AI agent, he mentioned that it could be helpful, but the main architecture of the fraud detection should not be used by an agent.
