"""predict(): one function that the demo and the evaluation both call.

The contract is fixed so that app.py, tests/test_predict.py and your own
evaluation code all agree on what goes in and what comes out. The model
part is yours (D2.6).

Output, for every track:

    {"score": float, "decision": str, "reasons": list[str]}

plus "host" (the hostname that was scored) and "time_ms" (how long scoring
took, in milliseconds, not counting the first-call model load) on Track 6, and optionally
"gate" (which rule fired) on Track 1. "decision" must be one of
decision.DECISIONS[track]. "reasons" is for the person reading the demo:
short strings, most important first, and an empty list is allowed.

Input, by track:

    1, 2   a DataFrame of one card's recent transactions, oldest first, with
           the Sparkov columns (at least cc_num, amt, unix_time)
    3      one transfer as a dict of PaySim columns
    4      one application as a dict of Base.csv columns
    6      a URL as a string; predict() reduces it to the hostname
    7      one transaction as a dict with V1..V28, Amount and Time
    9      an Elliptic txId (int); predict() looks it up in the data
    10     a month index (int); score is the drift measure for that month
"""

from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd

import config
from src import data
from src.decision import DECISIONS

import torch
from pathlib import Path
from src.models import CharCNN
from src.features import encode_hostname

REQUIRED_KEYS = ("score", "decision", "reasons")

# The minimum each dict-shaped input has to carry. The loaders have the full
# column lists; these are the ones a model can't do without.
_REQUIRED_FIELDS = {
    3: ("step", "type", "amount"),
    4: ("month", "customer_age"),
    7: tuple(f"V{i}" for i in range(1, 29)) + ("Amount", "Time"),
}


def validate_input(track: int, x) -> None:
    """Raise TypeError or ValueError if x isn't the right shape for the track."""
    if track in (1, 2):
        if not isinstance(x, pd.DataFrame):
            raise TypeError(f"Track {track} expects a DataFrame of one card's transactions, got {type(x).__name__}")
        if len(x) == 0:
            raise ValueError("Empty DataFrame: predict() needs at least one transaction")
        missing = {"cc_num", "amt", "unix_time"} - set(x.columns)
        if missing:
            raise ValueError(f"Missing columns: {sorted(missing)}")
        if x["cc_num"].nunique() != 1:
            raise ValueError("predict() scores one card at a time; the rows have more than one cc_num")
        if not x["unix_time"].is_monotonic_increasing:
            raise ValueError("Rows must be oldest first (sort by unix_time)")
    elif track in (3, 4, 7):
        if not isinstance(x, dict):
            raise TypeError(f"Track {track} expects a dict of one row's columns, got {type(x).__name__}")
        missing = [f for f in _REQUIRED_FIELDS[track] if f not in x]
        if missing:
            raise ValueError(f"Missing fields: {missing}")
    elif track == 6:
        if not isinstance(x, str) or not x.strip():
            raise TypeError("Track 6 expects a non-empty URL string")
    elif track in (9, 10):
        if isinstance(x, bool) or not isinstance(x, (int, np.integer)):
            raise TypeError(f"Track {track} expects an int, got {type(x).__name__}")
        if track == 10 and not 0 <= int(x) <= 7:
            raise ValueError("Month index must be between 0 and 7")
    else:
        raise ValueError(f"Unknown track {track}")


def validate_output(track: int, out) -> dict:
    """Raise if `out` doesn't meet the contract; return it unchanged if it does.

    Used by app.py and tests/test_predict.py. Call it on your own output
    while you're wiring things up: it tells you what's off.
    """
    if not isinstance(out, dict):
        raise TypeError(f"predict() must return a dict, got {type(out).__name__}")
    missing = [k for k in REQUIRED_KEYS if k not in out]
    if missing:
        raise ValueError(f"predict() output is missing keys: {missing}")
    score = out["score"]
    if isinstance(score, bool) or not isinstance(score, (int, float, np.integer, np.floating)):
        raise TypeError(f"'score' must be a float, got {type(score).__name__}")
    if not np.isfinite(float(score)):
        raise ValueError(f"'score' must be a finite number, got {score}")
    if out["decision"] not in DECISIONS[track]:
        raise ValueError(f"'decision' must be one of {DECISIONS[track]}, got {out['decision']!r}")
    reasons = out["reasons"]
    if not isinstance(reasons, list) or not all(isinstance(r, str) for r in reasons):
        raise TypeError("'reasons' must be a list of strings")
    if track == 6 and not isinstance(out.get("host"), str):
        raise ValueError("Track 6 output must include 'host', the hostname that was scored")
    return out


def load_model():
    model_path = (
        Path(__file__).resolve().parent.parent
        / "models"
        / "best_char_cnn.pth"
    )

    model = CharCNN()

    model.load_state_dict(
        torch.load(
            model_path,
            map_location="cpu",
            weights_only=True
        )
    )

    model.eval()

    return model


def load_thresholds() -> dict:
    """The warn and block thresholds chosen on validation by
    decision.choose_thresholds() and saved in models/thresholds.json."""
    path = Path(__file__).resolve().parent.parent / "models" / "thresholds.json"
    with open(path) as f:
        return json.load(f)


_MODEL = None
_THRESHOLDS = None


def predict(x, model=None) -> dict:
    """Score one input and turn the score into a decision. See the module
    docstring for the contract.

    model: pass an object to use instead of load_model(). Handy for tests.
    """
    track = config.require_track()
    validate_input(track, x)

    global _MODEL, _THRESHOLDS
    if model is None:
        if _MODEL is None:
            _MODEL = load_model()
        model = _MODEL
    if _THRESHOLDS is None:
        _THRESHOLDS = load_thresholds()

    if track == 6:
      start = time.perf_counter()  # after the model is loaded, so loading isn't timed
      host = data.extract_hostname(x)

      encoded = encode_hostname(host)

      X = torch.from_numpy(encoded).unsqueeze(0)

      with torch.inference_mode():
          logits = model(X)
          score = torch.sigmoid(logits).item()  # the model sees this, not the URL; return it as "host"
      # Thresholds chosen on validation by decision.choose_thresholds() (D3.1).
      warn_t = _THRESHOLDS["warn"]
      block_t = _THRESHOLDS["block"]

      if score >= block_t:
          decision = "block"
          reasons = [
              f"Phishing score {score:.2f} is at or above the block "
              f"threshold of {block_t:.2f}."
          ]
      elif score >= warn_t:
          decision = "warn"
          reasons = [
              f"Phishing score {score:.2f} is between the warn threshold "
              f"of {warn_t:.2f} and the block threshold of {block_t:.2f}."
          ]
      else:
          decision = "open"
          reasons = [
              f"Phishing score {score:.2f} is below the warn threshold "
              f"of {warn_t:.2f}."
          ]
      out = {
        "score": score,
        "decision": decision,
        "reasons": reasons,
        "host": host,
        "time_ms": (time.perf_counter() - start) * 1000,
    }

    return validate_output(track, out)
    

from src.scam import predict_scam
