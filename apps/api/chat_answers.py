"""Render chat replies from classifier findings and saved reports."""

import re

from src.data import extract_hostname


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


def answer_turn(outcome, *, select):
    if outcome["route"] in ("clarify", "out_of_scope"):
        return outcome["reply"]
    earlier = "\n".join(_reports(report, select) for report in outcome["related_reports"])
    sections = []
    timings = []
    if outcome["route"] == "analyze":
        checks = outcome["tool_results"]
        scam_message = any(c["tool"] == "analyze_message" and c["result"]["status"] == "ok"
                           and c["result"]["prediction"].get("label") in ("scam", "spam") for c in checks)
        findings = [_finding(check, scam_message=scam_message) for check in checks]
        for check in checks:
            if check["tool"] == "analyze_url":
                elapsed = check["result"].get("prediction", {}).get("time_ms")
                duration = f"{elapsed:.2f} ms" if elapsed is not None else "Timing unavailable"
                timings.append(f"{check['arguments']['url']} — {duration}")
        sections.append("Current finding\n" + "\n\n".join(findings))
    sections.append("Earlier reports\n" + earlier)
    if timings:
        sections.append("Phishing model time\n" + "\n".join(timings))
    return "\n\n".join(sections)
