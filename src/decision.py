"""The cost of each kind of mistake, and the thresholds that follow from it.

The table format is provided. The numbers are yours (D1.6), and the rules
that turn scores into decisions are yours too (D3.1).
"""

import json

import numpy as np

import config

# The decisions each track's system can make. predict() must return one of
# these for your track; test_predict.py checks it.
DECISIONS = {
    1: ("allow", "block"),
    2: ("allow", "hold"),
    3: ("release", "hold"),
    4: ("approve", "verify", "decline"),
    6: ("open", "warn", "block"),
    7: ("queue", "skip"),
    9: ("escalate", "watch", "clear"),
    10: ("keep", "alert", "retrain"),
}

# What was actually true, per track. "fraud" covers phishing and illicit too.
TRUTHS = ("legit", "fraud")

# One entry per (truth, decision) pair, in dollars, for your track. A cost
# can be a number or the string "amount", meaning the transaction's own
# amount (a missed fraud usually costs what it took).
#
# Fill in every pair for your track. The two defaults the deliverable
# document gives: a missed fraud costs its amount, and a wrongly blocked
# customer costs $15, unless you can argue for other numbers. Tracks with a
# middle decision (verify, warn, watch, alert) have to price that step too:
# a manual check isn't free, and a warning that's ignored isn't a block.
#
# TODO D1.6: replace every None below with a number or "amount", and justify
# each one in the report.
COSTS = {
    # Track 6 (phishing links). No amounts in the data, so every cost is a
    # fixed dollar estimate. Justifications are in the report, section 6.
    ("legit", "open"): 0,     # correct: the user goes where they meant to
    ("legit", "warn"): 1,     # a few seconds of friction; some users give up
    ("legit", "block"): 15,   # course default for a wrongly blocked customer
    ("fraud", "open"): 150,   # ~30% of visitors enter details x ~$500 per stolen account
    ("fraud", "warn"): 30,    # ~20% click through a warning x $150
    ("fraud", "block"): 0,    # correct: the attack is stopped
}


def cost_table_template(track: int | None = None) -> dict:
    """Every (truth, decision) pair for a track, with None as the cost.

    Copy the printed result into COSTS above and fill in the numbers.
    """
    track = config.require_track() if track is None else track
    return {(truth, decision): None for truth in TRUTHS for decision in DECISIONS[track]}


def check_costs(track: int | None = None) -> None:
    """Raise if COSTS is missing a pair or still has a None in it."""
    track = config.require_track() if track is None else track
    missing = [pair for pair in cost_table_template(track) if pair not in COSTS]
    empty = [pair for pair, cost in COSTS.items() if cost is None]
    if missing or empty:
        raise ValueError(
            f"COSTS in src/decision.py is incomplete (D1.6). Missing: {missing}; still None: {empty}"
        )


THRESHOLDS_PATH = config.MODELS_DIR / "thresholds.json"

# Track 6 target: block at most 1% of legitimate links.
BLOCK_CAP = 0.01
# Our cap on the middle decision: warn or block at most 5% of legitimate
# links, so that warnings stay rare enough for people to read them.
ACTION_CAP = 0.05


def evaluate(y_true, scores, warn_t, block_t):
    """Total cost under COSTS, plus the two rates the caps check, links
    scoring at or above block_t are blocked, those at or above warn_t are
    warned, and the rest are opened.

    Returns (cost, block_rate, action_rate), where block_rate is the share
    of legitimate links blocked and action_rate the share warned or blocked.
    """
    y_true = np.asarray(y_true)
    scores = np.asarray(scores)
    legit = y_true == 0
    phish = y_true == 1

    block = scores >= block_t
    warn = (scores >= warn_t) & ~block
    open_ = scores < warn_t

    # (legit, open) and (fraud, block) are correct decisions and cost $0.
    cost = (COSTS[("legit", "warn")] * (legit & warn).sum()
            + COSTS[("legit", "block")] * (legit & block).sum()
            + COSTS[("fraud", "open")] * (phish & open_).sum()
            + COSTS[("fraud", "warn")] * (phish & warn).sum())

    block_rate = (legit & block).sum() / legit.sum()
    action_rate = (legit & (warn | block)).sum() / legit.sum()
    return float(cost), float(block_rate), float(action_rate)


def choose_thresholds(y_true, scores, amounts=None, n_candidates=101,
                      block_cap=BLOCK_CAP, action_cap=ACTION_CAP, save=True):
    """Pick the warn and block thresholds that minimise total cost under
    COSTS on the validation set, while blocking at most block_cap and
    warning or blocking at most action_cap of legitimate links.

    Candidates are quantiles of the validation scores. warn == block is
    allowed and means no warn zone. amounts is unused on Track 6, where
    every cost is a fixed dollar figure.

    Returns {"warn": ..., "block": ...} and, if save is True, writes it to
    models/thresholds.json for predict() to read.
    """
    scores = np.asarray(scores)
    candidates = np.unique(np.quantile(scores, np.linspace(0, 1, n_candidates)))

    results = []
    for warn_t in candidates:
        for block_t in candidates:
            if warn_t > block_t:
                continue  # warn must be at or below block
            cost, block_rate, action_rate = evaluate(y_true, scores, warn_t, block_t)
            if block_rate <= block_cap and action_rate <= action_cap:
                results.append((cost, warn_t, block_t))

    if not results:
        raise ValueError("No threshold pair meets both caps; loosen a cap or add candidates")

    _, warn_t, block_t = min(results)
    thresholds = {"warn": float(warn_t), "block": float(block_t)}

    if save:
        THRESHOLDS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(THRESHOLDS_PATH, "w") as f:
            json.dump(thresholds, f, indent=2)

    return thresholds
