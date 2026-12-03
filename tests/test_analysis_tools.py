"""Backend checks using synthetic predictions, independent of model training."""

import os
import unittest
from unittest.mock import patch

from apps.api.analysis_tools import analyze_message, analyze_url

URL = "https://www.Example.com:443/login?next=home"


class AnalysisToolsTest(unittest.TestCase):
    def test_preserves_course_decisions(self):
        for decision in ("open", "warn", "block"):
            with self.subTest(decision=decision):
                result = dict(host="example.com", score=0.4, decision=decision, reasons=[], time_ms=0.12345)
                with patch("src.predict.predict", return_value=result) as predictor:
                    with patch.dict(os.environ, MODEL_VERSION="test-fixture"):
                        response = analyze_url(URL)
                predictor.assert_called_once_with(URL)
                self.assertEqual(response, dict(status="ok", model_version="test-fixture",
                                                prediction=result))

    def test_invalid_links_skip_predictor(self):
        with patch("src.predict.predict") as predictor:
            for url in ("", "example.com", "ftp://example.com", "https://", "https://x:abc"):
                self.assertEqual(analyze_url(url)["reason_code"], "invalid_url")
            predictor.assert_not_called()

    def test_predictor_unavailable(self):
        for error in (NotImplementedError(), FileNotFoundError()):
            with patch("src.predict.predict", side_effect=error):
                response = analyze_url(URL)
                self.assertEqual(response["reason_code"], "model_unavailable")
                self.assertNotIn("prediction", response)

    def test_invalid_predictions(self):
        valid = dict(host="example.com", decision="warn", score=0.5, reasons=[])
        for result in ({}, dict(valid, score=float("nan")), dict(valid, host="other.example")):
            with patch("src.predict.predict", return_value=result):
                response = analyze_url(URL)
                self.assertEqual(response["reason_code"], "invalid_prediction")
                self.assertNotIn("prediction", response)

    def test_message_scores_exact_body(self):
        body = "  Claim your prize at " + URL + "\n"
        for label, score in (("scam", 0.85), ("legitimate", 0.01)):
            prediction = {"label": label, "score": score}
            with patch("src.predict.predict_scam", return_value=prediction) as predictor:
                self.assertEqual(analyze_message(body), {"status": "ok", "prediction": prediction})
                predictor.assert_called_once_with(body)

    def test_invalid_message_or_prediction(self):
        with patch("src.predict.predict_scam") as predictor:
            for text in (None, "   "):
                self.assertEqual(analyze_message(text)["reason_code"], "invalid_message")
            predictor.assert_not_called()
            for prediction in (None, {"label": "scam", "score": float("nan")},
                               {"label": "unknown", "score": 0.9}, {"label": "scam", "score": 1.1}):
                predictor.return_value = prediction
                self.assertEqual(analyze_message("test")["reason_code"], "invalid_prediction")
