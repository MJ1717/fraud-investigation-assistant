"""Offline predictor fixtures and evidence-grounded chat replies."""

import re
from types import SimpleNamespace

from apps.api.db.storage import normalize_text
from apps.api.request_router import _HOST, _QUOTED_BODY, _link_candidates
from src.data import extract_hostname


def fixture_router(*, user_text, active_evidence, pending_question):
    """Scripted demo patterns. All proposals still pass through the shared router validator."""
    text = user_text.strip()
    lower = text.lower()
    quote = _QUOTED_BODY.search(text)
    body = quote.group(quote.lastindex) if quote else None
    is_history = lower.startswith(("have we seen", "seen ", "find earlier", "find similar"))
    action = "history" if is_history else "analyze"
    proposal = {"route": action, "checks": []}
    if is_history and any(ref in lower for ref in ("that host", "that link", "that message")):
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


def _finding(check, *, scam_message):
    result = check["result"]
    spam = check["tool"] == "analyze_message"
    subject = "Message" if spam else extract_hostname(check["arguments"]["url"])
    if result["status"] != "ok":
        reason = result.get("message") or result.get("reason_code") or result["status"]
        return f"{subject} — {reason}"
    prediction = result["prediction"]
    if spam:
        label = prediction.get("label")
        if label in ("scam", "spam"):
            text = check["arguments"]["text"]
            card = re.search(r"\b(?:send|buy) (?:a |the )?(\$[0-9]+(?:[.,][0-9]+)* gift card)\b", text, re.I)
            advice = (f"Don’t send the {card[1]}." if card else
                      "Don’t send money, share verification codes, or follow payment instructions in the message.")
            return f"This message looks like a scam. Be careful. {advice}"
        if label == "legitimate":
            return ("The model didn’t flag this message as a scam. It can’t confirm the sender is trustworthy. "
                    "If the message asks for money or personal information, verify the request with the sender another way.")
        return "The message check was inconclusive. Verify the sender before acting on the message."

    decision = prediction.get("decision")
    if decision == "block":
        return (f"Block this website and avoid opening it. The model flagged {subject} for phishing. "
                "Don’t enter passwords or payment details there.")
    if decision == "open":
        finding = f"The model didn’t flag {subject} for phishing."
        if scam_message:
            return f"{finding} That doesn’t make the message trustworthy."
        return (f"{finding} It checked the hostname and can’t confirm the page is safe. "
                "Double-check the address before signing in or entering payment details.")
    if decision == "warn":
        return f"The model returned a phishing warning for {subject}. Be careful and verify the address before opening it."
    return f"The phishing check for {subject} was inconclusive. Verify the address before opening it."


def _reports(report, select):
    result = report["result"]
    spam = report["tool"] == "find_related_spam_reports"
    subject = "Spam" if spam else report["arguments"]["hostname"]
    if result["status"] != "ok":
        return f"{subject} — earlier-report lookup unavailable."
    matches = result["matches"]
    if not matches:
        return f"{subject} — No matching saved reports."
    if spam:
        candidates = {m["case_id"]: m for m in matches}
        cited = {}
        for choice in select(query=report["arguments"]["text"], candidates=matches):
            case_id, reason = choice["case_id"], choice["reason"]
            if case_id in candidates and isinstance(reason, str) and reason.strip():
                cited[case_id] = f"{case_id} ({candidates[case_id]['source_type']}) — {reason.strip()}"
        if not cited:
            return "I found similar wording, but no clearly related spam report."
        lines = list(cited.values())
    else:
        lines = [f"{m['case_id']} ({m['source_type']}) — {m['decision']}" for m in matches]
    noun = "report" if len(lines) == 1 else "reports"
    return f"{subject} — {len(lines)} related saved {noun}.\n" + "\n".join(lines)


def answer_turn(outcome, select=fixture_selections):
    if outcome["route"] in ("clarify", "out_of_scope"):
        return outcome["reply"]
    earlier = "\n".join(_reports(report, select) for report in outcome["related_reports"])
    sections = []
    if outcome["route"] == "analyze":
        checks = outcome["tool_results"]
        scam_message = any(c["tool"] == "analyze_message" and c["result"]["status"] == "ok"
                           and c["result"]["prediction"].get("label") in ("scam", "spam") for c in checks)
        findings = [_finding(check, scam_message=scam_message) for check in checks]
        sections.append("Current finding\n" + "\n\n".join(findings))
    sections.append("Earlier reports\n" + earlier)
    return "\n\n".join(sections)
