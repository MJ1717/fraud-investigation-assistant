"""Plan 9 grades report citations separately from URL paths and prose."""
import pytest

from tests.fixtures.chat import fixture_answer
from tests import evaluate_plan9 as evaluation


ORDER_ID = "11111111-2222-4333-8444-555555555555"


@pytest.mark.parametrize("invented_citation", [False, True])
def test_order_id_in_timing_url(monkeypatch, invented_citation):
    url = f"https://example.org/orders/{ORDER_ID}"
    result = {"status": "ok", "prediction": {"host": "example.org", "decision": "open", "time_ms": 0.12}}
    monkeypatch.setattr(evaluation, "LINK", lambda submitted_url: result)
    turn = {"route": "analyze", "body": None, "urls": [url]}
    data = {
        "route": "analyze", "assessment": "no_clear_indicators",
        "tool_results": [{"tool": "analyze_url", "arguments": {"url": url}, "result": result}],
        "related_reports": [{"tool": "find_related_phishing_reports",
                             "arguments": {"hostname": "example.org", "limit": 5},
                             "result": {"status": "ok", "matches": []}}],
    }
    reply = fixture_answer(data)
    assert url in reply.split("\nPhishing model time\n")[1]
    if invented_citation:
        reply = reply.replace("No matching saved reports.", f"No matching saved reports.\n{ORDER_ID} (demo) — warn")
    errors, _, _ = evaluation.grade(turn, {**data, "reply": reply}, [], (1, 0))
    assert errors == (["cited case IDs"] if invented_citation else [])


def test_real_history_citation_can_mention_an_order_id():
    body = "Claim your free prize"
    case_id = evaluation.SEEDS["prize-message"]
    turn = {"route": "history", "body": body, "urls": [], "hosts": [], "spam_cites": ["prize-message"]}
    data = {
        "route": "history",
        "related_reports": [{"tool": "find_related_spam_reports", "arguments": {"text": body, "limit": 10},
                             "result": {"status": "ok", "matches": [{"case_id": case_id, "source_type": "demo"}]}}],
        "reply": f"Earlier reports\nSpam — 1 related saved report.\n{case_id} (demo) — Mentions order {ORDER_ID}.",
    }
    errors, _, _ = evaluation.grade(turn, data, [], (0, 0))
    assert errors == []
