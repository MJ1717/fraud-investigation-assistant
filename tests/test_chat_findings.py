"""The current finding gives advice grounded in each completed check."""
import pytest

from tests.fixtures.chat import fixture_answer


@pytest.mark.parametrize(("tool", "verdict", "finding", "advice"), [
    ("analyze_message", {"label": "scam"}, "This message looks like a scam.", "Don’t send money"),
    ("analyze_message", {"label": "legitimate"}, "didn’t flag this message", "verify the request"),
    ("analyze_url", {"decision": "block"}, "flagged shop.example for phishing", "Block this website"),
    ("analyze_url", {"decision": "open"}, "Based on its hostname, shop.example looks safe to open.",
     "Double-check the address before entering a password or payment details."),
    ("analyze_url", {"decision": "warn"}, "phishing warning for shop.example", "verify the address"),
])
def test_verdict_and_caution(tool, verdict, finding, advice):
    args = {"text": "Please reply"} if tool == "analyze_message" else {"url": "https://shop.example/path"}
    result = {"status": "ok", "prediction": {**verdict, "score": 0.4321}}
    reply = fixture_answer({"route": "analyze", "related_reports": [],
                         "tool_results": [{"tool": tool, "arguments": args, "result": result}]})
    current, _, earlier = reply.partition("Earlier reports")
    assert finding in current and advice in current
    assert "0.4321" not in current
    if tool == "analyze_url":
        assert earlier.strip() == "Phishing model time\nhttps://shop.example/path — Timing unavailable"
    else:
        assert not earlier.strip()
