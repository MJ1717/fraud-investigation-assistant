"""Execute validated Plan 7 decisions. Chat owns reply generation and pending questions."""

from dataclasses import asdict
import logging

import psycopg

from apps.api.analysis_tools import analyze_message, analyze_url
from apps.api.db.storage import InvestigationStore, completed_check
from apps.api.request_router import Clarification, RouteDecision
from apps.api.review_tools import ReviewTools, lookup_requests
from src.data import extract_hostname

logger = logging.getLogger(__name__)


def _predict(adapter, target, hostname=None):
    try:
        result = adapter(target)
    except Exception:
        logger.exception("Classifier adapter failed")
        return {"status": "error", "reason_code": "prediction_failed"}
    if not completed_check(result) or (hostname is not None and result["status"] == "ok"
                                       and result["prediction"].get("host") != hostname):
        return {"status": "error", "reason_code": "invalid_prediction"}
    return result


def _lookups(tools, text, hosts, before_tool):
    reports = []
    for name, arguments in lookup_requests(text, hosts):
        before_tool("searching")
        if name == "find_related_spam_reports":
            result = tools.find_related_spam_reports(**arguments)
        else:
            result = tools.find_related_phishing_reports(**arguments, normalized=True)
        reports.append({"tool": name, "arguments": arguments, "result": result})
    return reports


def execute_route(decision: RouteDecision | Clarification, *, store: InvestigationStore, run_id,
                  user_text: str, client_request_id: str, spam_predictor=analyze_message,
                  phishing_predictor=analyze_url, before_tool=lambda stage: None) -> dict:
    """For analysis, store the source turn and resume any work already committed for its request ID."""
    output = {"status": "ok", "route": decision.route, "tool_results": [], "related_reports": [],
              "assessment": "not_applicable", "case_id": None}
    if decision.route == "clarify":
        return {**output, "reply": decision.question, "clarification": asdict(decision)}
    if decision.route == "out_of_scope":
        return {**output, "reply": decision.reply}
    try:
        if decision.route == "history":
            with store.connect() as conn:
                run = conn.execute("SELECT current_investigation_id FROM runs WHERE id = %s", (run_id,)).fetchone()
            if not run:
                raise KeyError("run_not_found")
            tools = ReviewTools(store, exclude_id=run["current_investigation_id"])
            output["related_reports"] = _lookups(tools, decision.message_text, decision.hostnames, before_tool)
            return output
        if decision.route != "analyze":
            raise ValueError("unknown_route")
        turn = store.append_message(run_id, "user", user_text, client_request_id,
                                    check_spam="spam" in decision.checks, spam_text=decision.message_text,
                                    accepted_urls=decision.urls)
        investigation = turn["investigation_id"]
        output.update(investigation_id=str(investigation), assessment=None)
        tools = ReviewTools(store, investigation, defer_save=True)
        # Session lock is released on disconnect (including a crash). Autocommit keeps
        # PostgreSQL out of a transaction while a potentially slow predictor runs.
        with store.connect() as conn:
            conn.autocommit = True
            conn.execute("SELECT pg_advisory_lock(%s::bigint)", (-turn["id"],))
            recorded = store.recorded_results(conn, investigation)
            if "spam" in decision.checks:
                body = decision.message_text
                if "spam" not in recorded:
                    before_tool("checking_message")
                    recorded["spam"] = _predict(spam_predictor, body)
                    receipt = tools.record_spam_result(body, recorded["spam"])
                    if receipt["status"] != "ok":
                        return {**output, **receipt}
                output["tool_results"].append({"tool": "analyze_message", "arguments": {"text": body},
                                               "result": recorded["spam"]})
            for position, url in enumerate(decision.urls):
                key = str(position)
                if key not in recorded:
                    before_tool("checking_link")
                    recorded[key] = _predict(phishing_predictor, url, extract_hostname(url))
                    receipt = tools.record_phishing_result(position, url, recorded[key])
                    if receipt["status"] != "ok":
                        return {**output, **receipt}
                output["tool_results"].append({"tool": "analyze_url", "arguments": {"url": url},
                                               "result": recorded[key]})
            state = conn.execute("SELECT saved_at, assessment, related_reports FROM investigations WHERE id = %s",
                                 (investigation,)).fetchone()
            if state["saved_at"] is not None:
                return {**output, "related_reports": state["related_reports"], "assessment": state["assessment"],
                        "case_id": str(investigation), "already_existed": True}
            reports = _lookups(tools, decision.message_text, map(extract_hostname, decision.urls), before_tool)
            output["related_reports"] = reports
            for report in reports:
                if report["result"].get("reason_code") == "database_unavailable":
                    return {**output, **report["result"]}
            before_tool("finalizing")
            receipt = tools.save_case()
            return {**output, **receipt}
    except psycopg.Error:
        return {**output, "status": "error", "reason_code": "database_unavailable", "retryable": True}
