
import torch
from pathlib import Path
from transformers import (
    AutoTokenizer,
    AutoModelForSequenceClassification
)

MODEL_NAME = "rehan-ml/scamshield-scam-detector"
MODEL_REVISION = "0aca58d73bc34d17b247496aa5216fd04aaa39aa"

WEIGHTS_PATH = (
    Path(__file__).resolve().parent.parent
    / "models"
    / "scam_weights.pth"
)

_MODEL = None
_TOKENIZER = None


def load_scam_model():
    global _MODEL, _TOKENIZER

    if _MODEL is None:

        tokenizer = AutoTokenizer.from_pretrained(
            MODEL_NAME,
            revision=MODEL_REVISION
        )

        model = AutoModelForSequenceClassification.from_pretrained(
            MODEL_NAME,
            revision=MODEL_REVISION
        )

        weights = torch.load(
            WEIGHTS_PATH,
            map_location="cpu",
            weights_only=True
        )

        prefixes = (
            "distilbert.transformer.layer.4.",
            "distilbert.transformer.layer.5.",
            "pre_classifier.",
            "classifier."
        )

        expected_keys = {
            name for name in model.state_dict()
            if name.startswith(prefixes)
        }

        if set(weights) != expected_keys:
            raise RuntimeError("Invalid scam model checkpoint")

        model.load_state_dict(weights, strict=False)
        model.eval()

        _TOKENIZER = tokenizer
        _MODEL = model

    return _MODEL, _TOKENIZER


def predict_scam(text: str) -> dict:

    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected a non-empty message")

    model, tokenizer = load_scam_model()

    inputs = tokenizer(
        text,
        return_tensors="pt",
        truncation=True,
        max_length=512
    )

    with torch.inference_mode():
        outputs = model(**inputs)
        probabilities = torch.softmax(outputs.logits, dim=1)

    score = probabilities[0, 1].item()

    return {
        "score": score,
        "label": "scam" if score >= 0.5 else "legitimate"
    }
