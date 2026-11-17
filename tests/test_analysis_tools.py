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
                result = dict(host="example.com", score=0.4, decision=decision, reasons=[])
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

    def test_message_placeholder(self):
        for message in ("Claim a prize", "Visit " + URL):
            response = analyze_message(message)
            self.assertEqual(response["status"], "unsupported")
            self.assertEqual(response["reason_code"], "message_scoring_unavailable")
            self.assertNotIn("prediction", response)
