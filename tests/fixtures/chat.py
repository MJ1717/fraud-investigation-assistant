"""Deterministic routing and relevance fixtures for offline tests."""

import re
from types import SimpleNamespace

from apps.api.db.storage import normalize_text
from apps.api.request_router import _HOST, _QUOTED_BODY, _link_candidates
from functools import partial

from apps.api.chat_answers import answer_turn


def fixture_router(*, user_text, active_evidence, pending_question):
    """Scripted demo patterns. All proposals still pass through the shared router validator."""
    text = user_text.strip()
    lower = text.lower()
    quote = _QUOTED_BODY.search(text)
    body = quote.group(quote.lastindex) if quote else None
    is_history = lower.startswith(("have we seen", "seen ", "find earlier", "find similar"))
    action = "history" if is_history else "analyze"
    proposal = {"route": action, "checks": []}
    if pending_question.get("choices") and lower in ("the second one", "the second one, please."):
        proposal.update(route=pending_question["resume_route"], checks=list(pending_question["checks"]),
                        answers_question=True, choice_number=2)
    elif is_history and any(ref in lower for ref in ("that host", "that link", "that message")):
        ref = re.search(r"that (?:host|link|message)", text, re.I).group()
        proposal.update(checks=["spam" if "message" in ref.lower() else "phishing"], previous_reference=ref)
    elif is_history and body is not None:
        proposal.update(checks=["spam"], message_text=body)
    elif is_history:
        hosts = _HOST.findall(text)
        proposal.update(checks=["phishing"], phishing_targets=hosts)
    elif body is not None and lower.startswith(("is this spam", "is this a scam", "check this message", "check for spam", "check for scams")):
        proposal.update(checks=["spam"], message_text=body)
        if lower.startswith("check this message"):
            links = [min(options, key=len) for options in _link_candidates(body)]
            if links:
                proposal.update(checks=["spam", "phishing"], phishing_targets=links)
    else:
        links = [min(options, key=len) for options in _link_candidates(text)]
        if links:
            # The URL-only and explicit link-check examples request phishing.
            just_links = text.split() == links
            phishing_only = just_links or lower.startswith(("is this link phishing", "check this link"))
            proposal.update(checks=["phishing"] if phishing_only else ["spam", "phishing"],
                            phishing_targets=links, message_text=None if phishing_only else user_text)
        elif lower in ("check this", "is this spam?", "is this a scam?", "check this link", "is this phishing?"):
            checks = ["spam"] if "spam" in lower or "scam" in lower else ["phishing"] if lower != "check this" else []
            proposal.update(route="clarify", resume_route="analyze", checks=checks)
        elif lower.startswith(("claim your", "claims yours")):
            proposal.update(checks=["spam"], message_text=user_text)
        elif pending_question.get("checks") == ("spam",) and lower not in ("hi", "hello"):
            proposal.update(checks=["spam"], message_text=user_text, answers_question=True,
                            route=pending_question["resume_route"])
        else:
            proposal.update(route="out_of_scope")
    return SimpleNamespace(proposal=proposal)


def fixture_selections(*, query, candidates):
    """Script the exact-body and prize-claim examples. Other candidate meanings await live evaluation."""
    prize = {"claim your free prize", "claims yours free prize"}
    code_request = "please share your account verification code with the person who called about your support ticket."
    code_variants = {code_request, code_request.replace("verification", "verificaton")}
    selected = []
    for match in candidates:
        old, new = normalize_text(match["text"]), normalize_text(query)
        if old == new:
            reason = "The earlier report contains the same message."
        elif old in prize and new in prize:
            reason = "Both messages ask the recipient to claim a free prize."
        elif old in code_variants and new in code_variants:
            reason = "Both messages ask the recipient to share a verification code with the caller."
        else:
            continue
        selected.append({"case_id": match["case_id"], "reason": reason})
    return selected


fixture_answer = partial(answer_turn, select=fixture_selections)


def fixture_dependencies(deadline):
    return {"predictor": fixture_router, "answer": fixture_answer}
