"""Test the real DSPy signature, Responses wire format and budget, with zero network calls."""
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import Mock, patch

import httpx
import pytest

from apps.api.chat_mode import LiveChatError
from apps.api.live_chat import LiveAgent, chat_dependencies, reserve
from apps.api.request_router import RouteDecision, route_request


from tests.fixtures.openai_response import response


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-only")
    return LiveAgent(time.monotonic() + 90, ledger=tmp_path / "usage", post=Mock())


def test_responses_route_and_usage(agent):
    url = "https://example.com/login"
    agent.post.return_value = response({"proposal": {"route": "analyze", "checks": ["phishing"], "phishing_targets": [url]}})
    assert route_request(url, predictor=agent.route) == RouteDecision("analyze", ("phishing",), urls=(url,))
    args, kwargs = agent.post.call_args
    assert args == ("https://api.openai.com/v1/responses",)
    wire = json.loads(kwargs["content"])
    assert (wire["model"], wire["reasoning"], wire["store"]) == ("gpt-6-luna", {"effort": "medium"}, False)
    assert 0 < wire["max_output_tokens"] <= 16384
    assert url in wire["input"][0]["content"]
    with closing(sqlite3.connect(agent.ledger)) as db:
        assert db.execute("SELECT input_tokens,output_tokens,amount,status FROM calls").fetchone() == (20, 15, 8600, "metered")


def test_relevance_inputs_are_bounded(agent):
    agent.post.return_value = response({"selections": [{"case_id": "3", "reason": "Same claim."}]})
    candidates = [{"case_id": str(i), "text": f"body #{i}", "other": "internal flag"} for i in range(12)]
    assert agent.select(query="submitted body", candidates=candidates) == [{"case_id": "3", "reason": "Same claim."}]
    wire = json.loads(agent.post.call_args.kwargs["content"])
    user = wire["input"][0]["content"]
    assert all(s in user for s in ["body #9", "submitted body"])
    assert all(s not in user for s in ["body #10", "internal flag"])


def test_provider_errors_and_retries_are_budgeted(agent, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(LiveChatError, match="OPENAI_API_KEY"):
        route_request("hi", predictor=agent.route)
    assert not agent.ledger.exists()
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-only")
    agent.post.side_effect = [httpx.ReadTimeout("fixture"), response("bad JSON"), response({"selections": [7]})]
    with pytest.raises(TimeoutError):
        route_request("hi", predictor=agent.route)
    with pytest.raises(LiveChatError, match="invalid answer"):
        route_request("hi", predictor=agent.route)
    with pytest.raises(LiveChatError, match="invalid answer"):
        agent.select(query="a", candidates=[])
    with closing(sqlite3.connect(agent.ledger)) as db:
        rows = list(db.execute("SELECT status, amount FROM calls ORDER BY id"))
        assert rows[0][0] == "reserved" and rows[0][1] > rows[1][1]
        assert rows[1:] == [("metered",8600)] * 2


def test_budget_survives_restart_and_concurrent_reservations(agent):
    def attempt(_):
        try:
            return reserve(agent.ledger, "route", 1000)
        except LiveChatError:
            return None
    with patch("apps.api.live_chat.BUDGET_NANODOLLARS", 9_000_000), ThreadPoolExecutor(2) as pool:
        assert sum(x is not None for x in pool.map(attempt, range(2))) == 1
        with pytest.raises(LiveChatError, match="budget"):
            route_request("hi", predictor=agent.route)
    agent.post.assert_not_called()


@pytest.mark.parametrize("old_setting", [None, "offline", "live"])
def test_website_always_uses_live_agent(monkeypatch, old_setting):
    if old_setting is None:
        monkeypatch.delenv("CHAT_MODE", raising=False)
    else:
        monkeypatch.setenv("CHAT_MODE", old_setting)
    deps = chat_dependencies(0)
    agent = deps["predictor"].__self__
    assert isinstance(agent, LiveAgent)
    assert deps["predictor"] == agent.route
    assert deps["answer"].keywords["select"] == agent.select
