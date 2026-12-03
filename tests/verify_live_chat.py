"""Opt-in Milestone 4A evaluation. Run as python -m tests.verify_live_chat."""
import argparse
from contextlib import closing, ExitStack
from dataclasses import asdict
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
from unittest.mock import Mock, patch
from uuid import uuid4

import uvicorn
from fastapi.staticfiles import StaticFiles

from apps.api import live_chat
from apps.api.analysis_tools import analyze_message, analyze_url
from apps.api.chat import run_chat
from tests.fixtures.chat import fixture_router
from apps.api.main import app, get_store
from apps.api.request_router import Evidence, RoutingError, RunContext, route_request
from apps.api.route_executor import execute_route
from apps.api.review_tools import ReviewTools
from src.data import extract_hostname
from tests.fixtures.predictions import same_classifier_result
from tests.test_investigation_storage import SPAM, StorageTests
from tests.test_request_router import RUN, URL, SECOND, labeled_turns


def evaluate_route(store, scripted, text, proposal, expected):
    if scripted is not None:
        scripted.append({"proposal": proposal})
    context = RunContext(RUN, Evidence(RUN, urls=(URL, SECOND))) if text == "Have we seen that host before?" else None
    baseline = route_request(text, context, predictor=fixture_router)
    agent = live_chat.LiveAgent(time.monotonic() + 90)
    decision = route_request(text, context, predictor=agent.route)
    print(json.dumps(dict(input=text, expected=asdict(expected), offline=asdict(baseline),
                          actual=asdict(decision)), default=str), flush=True)
    assert decision.route == expected.route
    if decision.route == "clarify":
        assert decision.resume_route == expected.resume_route and not decision.choices
    else:
        assert set(decision.checks) == set(expected.checks)
        assert (decision.message_text, decision.urls, decision.hostnames) == (
            expected.message_text, expected.urls, expected.hostnames)
    spam = Mock(return_value=SPAM)
    phishing = Mock(side_effect=lambda url: {"status": "ok", "prediction": {"host": extract_hostname(url),
                                                                             "decision": "open", "score": 0.1}})
    result = execute_route(decision, store=store, run_id=store.create_run(), user_text=text,
                           client_request_id=str(uuid4()), spam_predictor=spam, phishing_predictor=phishing)
    assert result["status"] == "ok"
    if expected.route == "history" and expected.checks == ("phishing",):
        assert [(r["tool"], r["arguments"], r["result"]["status"]) for r in result["related_reports"]] == [
            ("find_related_phishing_reports", {"hostname": host, "limit": 5}, "ok") for host in expected.hostnames]
        assert result.get("investigation_id") is None and result["case_id"] is None
    assert [c.args[0] for c in spam.call_args_list] == (
        [expected.message_text] if expected.route == "analyze" and "spam" in expected.checks else [])
    assert [c.args[0] for c in phishing.call_args_list] == list(expected.urls if expected.route == "analyze" else ())


def evaluate_routes(store, scripted):
    failures = []
    for text, proposal, expected in labeled_turns():
        try:
            evaluate_route(store, scripted, text, proposal, expected)
        except (AssertionError, RoutingError) as error:
            failures.append(text)
            print(f"Routing mismatch for {text!r}: {type(error).__name__} {error}", flush=True)
    return failures


def evaluate_relevance(store, scripted):
    query = "Please share your account verification code with the person who called about your support ticket."
    run = store.create_run()
    previous = store.create_run()
    for i, body in enumerate([query.replace("Please share", "Please never share"), query.replace("verification", "verificaton")]):
        row = store.append_message(previous, "user", body, str(uuid4()), check_spam=True)
        saved = store.save_investigation(row["investigation_id"], assessment="suspicious", spam_result=SPAM, source_type="demo")
        case_id = str(saved["case_id"])
        if scripted is not None:
            scripted.extend([{"proposal": {"route": "history", "checks": ["spam"], "message_text": query}},
                             {"selections": [{"case_id": case_id, "reason": "Both ask to share the code."}] if i else []}])
        deadline = time.monotonic() + 90
        result = run_chat(store, run, f'Have we seen a message like “{query}” before?', str(uuid4()), deadline=deadline,
                          admit=lambda: None, **live_chat.chat_dependencies(deadline))
        print(result["reply"], flush=True)
        assert len(result["related_reports"][0]["result"]["matches"]) == i + 1
        if i == 0:
            reversed_id = case_id
            assert "no clearly related" in result["reply"]
        else:
            assert case_id in result["reply"] and "1 related saved report" in result["reply"]
        assert reversed_id not in result["reply"]


def mixed_error_fixture(store):
    # Recorded results deliberately exercise repeated hosts, long URLs, and a failed search.
    from psycopg.types.json import Jsonb
    urls = ["https://fixture.example/" + "a" * 180, "https://fixture.example/b"]
    text = "Fixture request for a gift card"
    seed = store.append_message(store.create_run(), "user", text, "seed", check_spam=True)
    store.save_investigation(seed["investigation_id"], assessment="suspicious", spam_result=SPAM, source_type="demo")
    row = store.append_message(store.create_run(), "user", text, "mixed", check_spam=True, accepted_urls=urls)
    case_id = row["investigation_id"]
    ReviewTools(store, case_id).find_related_spam_reports(text)
    failed_lookup = {"tool": "find_related_phishing_reports", "arguments": {"hostname": "fixture.example"},
                     "result": {"status": "error", "reason_code": "lookup_failed"}}
    with store.connect() as conn:
        conn.execute("UPDATE investigations SET related_reports = related_reports || %s WHERE id = %s",
                     (Jsonb([failed_lookup]), case_id))
    warning = {"status": "ok", "prediction": {"host": "fixture.example", "decision": "warn", "score": 0.7}}
    failed = {"status": "error", "reason_code": "prediction_failed", "message": "Link scoring failed."}
    store.save_investigation(case_id, assessment="suspicious", source_type="demo", spam_result=SPAM,
                             link_results=zip(urls, (warning, failed)))
    return str(case_id)


def browser(store, scripted):
    scam = "Congratulations! You won a $1,000 prize. Send a $50 gift card to claim it today."
    normal = "Hey, are we still meeting for lunch at noon? I can grab us a table."
    samples = [f'Is this a scam? “{scam}”', f'Is this a scam? “{normal}”',
               scam + " Details at https://example.org/prize"]
    fixtures = {"failed": mixed_error_fixture(store)}
    url = "https://example.org/demo"
    row = store.append_message(store.create_run(), "user", url, str(uuid4()), accepted_urls=[url])
    historical = {"status": "ok", "prediction": {"host": "example.org", "decision": "warn", "score": 0.7}}
    store.save_investigation(row["investigation_id"], assessment="uncertain", link_results=[(url, historical)], source_type="demo")
    if scripted is not None:
        scripted.extend({"proposal": fixture_router(user_text=text, active_evidence={}, pending_question={}).proposal}
                        for text in ("https://example.com https://example.org", "Have we seen that host before?"))
        scripted.append({"proposal": {"route": "history", "checks": ["phishing"], "answers_question": True,
                                      "choice_number": 2}})
        scripted.extend({"proposal": fixture_router(user_text=text, active_evidence={}, pending_question={}).proposal}
                        for text in ("https://example.org/login", "https://example.org/login https://example.org/reset",
                                     *samples))
    app.dependency_overrides[get_store] = lambda: store
    app.mount("/", StaticFiles(directory="apps/web/dist", html=True))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            result = subprocess.check_output(["node", "apps/web/tests/live-chat.cjs",
                                              f"http://127.0.0.1:{sock.getsockname()[1]}", json.dumps(samples), json.dumps(fixtures)], text=True, timeout=420,
                                             env={k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"})
            print(result, flush=True)
            snapshot = json.loads(result)
            for check in [*snapshot["current"], snapshot["link"]]:
                assert same_classifier_result(check["result"], analyze_url(check["arguments"]["url"]))
            for check in snapshot["messages"]:
                assert check["result"] == analyze_message(check["arguments"]["text"])
            matches = ReviewTools(store).find_related_spam_reports(samples[-1])["matches"]
            assert any(m["case_id"] == snapshot["case_id"] and m["spam_label"] == "scam" for m in matches)
            with store.connect() as conn:
                count = conn.execute("""SELECT count(*) AS n FROM investigations i JOIN messages m
                    ON m.id=i.source_message_id WHERE m.run_id=%s""", (snapshot["run"],)).fetchone()["n"]
                assert count == 6  # three URL turns, two message checks, and the mixed turn
        finally:
            server.should_exit = True
            thread.join(10)
            app.dependency_overrides.pop(get_store, None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulate", action="store_true", help="replace only the OpenAI HTTP responses")
    args = parser.parse_args()
    if not args.simulate and not os.getenv("OPENAI_API_KEY", "").strip():
        parser.exit(2, "Live verification pending. Set OPENAI_API_KEY in the project .env.\n")
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, DEMO_PASSCODE=secrets.token_urlsafe(),
                                      SESSION_SECRET=secrets.token_urlsafe()))
        scripted = None
        if args.simulate:
            from tests.fixtures.openai_response import response
            scripted = []
            directory = stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.object(live_chat, "LEDGER", Path(directory) / "simulated.sqlite3"))
            stack.enter_context(patch.dict(os.environ, OPENAI_API_KEY="fixture-only"))
            stack.enter_context(patch("apps.api.live_chat.httpx.post", side_effect=lambda *a, **kw: response(scripted.pop(0))))
        StorageTests.setUpClass()
        stack.callback(StorageTests.doClassCleanups)
        try:
            routing_failures = evaluate_routes(StorageTests.store, scripted)
            evaluate_relevance(StorageTests.store, scripted)
            browser(StorageTests.store, scripted)
            if routing_failures:
                raise AssertionError(f"Routing examples that failed: {routing_failures!r}")
            if scripted is not None:
                assert not scripted
        finally:
            if live_chat.LEDGER.exists():
                with closing(sqlite3.connect(live_chat.LEDGER)) as db:
                    for row in db.execute("""SELECT model,effort,task,status,count(*),sum(input_tokens),
                        sum(output_tokens),sum(elapsed_ms),sum(amount)/1e9 FROM calls GROUP BY model,effort,task,status"""):
                        print("Cumulative model, effort, task, status, calls, input/output tokens, ms, USD:", row)
        print("Simulated rehearsal passed." if args.simulate else "Live verification passed.")


if __name__ == "__main__":
    main()
