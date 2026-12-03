"""Compare independent model calls without expecting identical execution times."""
from math import isfinite


def same_classifier_result(actual, reference):
    prediction = reference.get("prediction", {})
    if "time_ms" not in prediction:
        return actual == reference
    elapsed = actual.get("prediction", {}).get("time_ms")
    if type(elapsed) not in (int, float) or not isfinite(elapsed) or elapsed < 0:
        return False
    return actual == {**reference, "prediction": {**prediction, "time_ms": elapsed}}
