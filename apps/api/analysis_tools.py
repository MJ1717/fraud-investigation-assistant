"""Analysis tools for the investigation agent."""

import logging
import math
import os
from urllib.parse import urlsplit

from src import predict
from src.data import extract_hostname

logger = logging.getLogger(__name__)


def validated_url_hostname(url: str) -> str:
    """Validate one original URL and return the hostname used for scoring."""
    predict.validate_input(6, url)
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or not url.isprintable() or any(c.isspace() for c in url)
            or "\\" in url):
        raise ValueError("Expected one complete HTTP(S) URL")
    _ = parts.port  # Check for malformed or out-of-range ports.
    host = extract_hostname(url)
    if not host:
        raise ValueError("Missing hostname")
    return host


def analyze_url(url: str) -> dict:
    """Score a single HTTP(S) link using the Track 6 predictor."""
    try:
        host = validated_url_hostname(url)
    except (TypeError, ValueError):
        return {"status": "unsupported", "reason_code": "invalid_url",
                "message": "Provide one complete HTTP(S) link."}

    try:
        result = predict.predict(url)
    except (NotImplementedError, FileNotFoundError):
        return {"status": "error", "reason_code": "model_unavailable",
                "message": "Link scoring is unavailable.", "retryable": True}
    except Exception:
        logger.exception("Link predictor failed")
        return {"status": "error", "reason_code": "prediction_failed",
                "message": "Link scoring failed.", "retryable": False}

    try:
        predict.validate_output(6, result)
        if result["host"] != host:
            raise ValueError("Hostname mismatch")
    except (TypeError, ValueError):
        return {"status": "error", "reason_code": "invalid_prediction",
                "message": "The predictor returned an invalid result.", "retryable": False}

    response = {"status": "ok", "prediction": {
        "host": host, "score": float(result["score"]),
        "decision": result["decision"], "reasons": result["reasons"],
    }}
    elapsed = result.get("time_ms")
    if type(elapsed) in (float, int) and elapsed >= 0 and math.isfinite(elapsed):
        response["prediction"]["time_ms"] = elapsed
    if version := os.getenv("MODEL_VERSION"):
        response["model_version"] = version
    return response


def analyze_message(text: str) -> dict:
    """Score the selected message body with the fine-tuned scam classifier."""
    if not isinstance(text, str) or not text.strip():
        return {"status": "unsupported", "reason_code": "invalid_message",
                "message": "Provide a non-empty message."}
    try:
        prediction = predict.predict_scam(text)
    except OSError:
        logger.exception("Message model unavailable")
        return {"status": "error", "reason_code": "model_unavailable",
                "message": "Message scoring is unavailable.", "retryable": True}
    except Exception:
        logger.exception("Message predictor failed")
        return {"status": "error", "reason_code": "prediction_failed",
                "message": "Message scoring failed.", "retryable": False}

    score = prediction.get("score") if isinstance(prediction, dict) else None
    if (type(score) not in (int, float) or not 0 <= score <= 1
            or prediction.get("label") not in ("scam", "legitimate")):
        return {"status": "error", "reason_code": "invalid_prediction",
                "message": "The message predictor returned an invalid result.", "retryable": False}
    return {"status": "ok", "prediction": {"label": prediction["label"], "score": score}}
