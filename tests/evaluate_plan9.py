"""Run frozen chat scenarios against a fresh clone of the six-case database per trial."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from functools import lru_cache, partial
import json
import os
from pathlib import Path
import re
import secrets
import time
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from rapidfuzz.distance import Levenshtein

from apps.api import main, live_chat
from apps.api.analysis_tools import analyze_message, analyze_url
from apps.api.chat_answers import answer_turn
from tests.fixtures.chat import fixture_router
from apps.api.db.seed_demo import EXAMPLES, VERSION, seed
from apps.api.db.storage import InvestigationStore, migrate, normalize_text
from apps.api.request_router import CAPABILITIES
from src.data import extract_hostname
from tests.fixtures.predictions import same_classifier_result
from tests.test_investigation_storage import StorageTests

OUT = Path("reports/evaluation")
TRIAL = ContextVar("trial")
SEEDS = {e.key: str(uuid5(NAMESPACE_URL, f"urn:team5:{VERSION}:{e.key}:case")) for e in EXAMPLES}
MESSAGE = lru_cache(None)(analyze_message)
LINK = lru_cache(None)(analyze_url)
REPORT_ENTRY_ID = re.compile(r'^([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?=[ \t]+\([^()\n]+\))', re.MULTILINE | re.IGNORECASE)


def dependencies(deadline):
    trial = TRIAL.get()
    agent = live_chat.LiveAgent(deadline)
    router = agent.route if trial["arm"] == "live" else fixture_router

    def route(**inputs):
        result = router(**inputs)
        proposal = result.proposal
        trial["proposals"].append(proposal if isinstance(proposal, dict) else proposal.model_dump())
        return result

    return {"predictor": route, "answer": partial(answer_turn, select=agent.select)}


def expect(turn):
    route, body, urls = turn["route"], turn["body"], turn["urls"]
    hosts = list(dict.fromkeys(map(extract_hostname, urls))) if route == "analyze" else turn["hosts"]
    scans, searches, citations = [], [], set()
    if route == "analyze":
        if body is not None:
            scans.append(("analyze_message", {"text": body}, MESSAGE(body)))
        for url in urls:
            scans.append(("analyze_url", {"url": url}, LINK(url)))
    if body is not None:
        query = normalize_text(body)
        matches = []
        for i, e in enumerate(EXAMPLES):
            if e.check_message:
                similar = Levenshtein.normalized_similarity(query, normalize_text(e.message))
                if similar >= 0.9:
                    matches.append((similar, i, SEEDS[e.key]))
        searches.append(("find_related_spam_reports", {"text": body, "limit": 10},
                         [item[2] for item in sorted(matches, reverse=True)]))
        citations.update(SEEDS[key] for key in turn["spam_cites"])
    for host in hosts:
        ids = [SEEDS[e.key] for e in reversed(EXAMPLES) if e.url and extract_hostname(e.url) == host]
        searches.append(("find_related_phishing_reports", {"hostname": host, "limit": 5}, ids))
        citations.update(ids)
    return scans, searches, citations


def grade(turn, data, proposals, deltas):
    scans, searches, cites = expect(turn)
    route, reply = turn["route"], data.get("reply", "")
    # History-only replies start with the heading; analysis replies put it after the findings.
    current, _, history = ("\n" + reply).partition("\nEarlier reports\n")
    history = history.partition("\nPhishing model time\n")[0]
    actual_scans = [(c["tool"], c["arguments"], c["result"]) for c in data.get("tool_results", [])]
    reports = data.get("related_reports", [])
    tool_ok = (data.get("route") == route and [c[:2] for c in actual_scans] == [c[:2] for c in scans]
               and [(r["tool"], r["arguments"]) for r in reports] == [s[:2] for s in searches])
    errors = []
    if not tool_ok:
        errors.append("route or tool targets")
    if len(actual_scans) != len(scans) or any(
        actual[:2] != expected[:2] or not same_classifier_result(actual[2], expected[2])
        for actual, expected in zip(actual_scans, scans)
    ):
        errors.append("classifier findings")
    if any(r.get("status") != "ok" for _, _, r in scans):
        errors.append("reference classifier unavailable")
    if tool_ok:
        for r, (name, _, ids) in zip(reports, searches):
            matches = r["result"].get("matches", [])
            if r["result"].get("status") != "ok" or [m["case_id"] for m in matches] != ids:
                errors.append("retrieved cases")
            if any(m["source_type"] != "demo" for m in matches):
                errors.append("source attribution")
            for m in matches:
                if m["case_id"] in cites and m["case_id"]+" (demo)" not in history:
                    errors.append("missing citation or demo label")
                if name == "find_related_phishing_reports" and m["case_id"] in ids:
                    decision = next(e.decision for e in EXAMPLES if SEEDS[e.key] == m["case_id"])
                    if m.get("decision") != decision or f"{m['case_id']} (demo) — {decision}" not in history:
                        errors.append("historical decision")
                if name == "find_related_spam_reports" and turn["body"] == "claims yours free prize" and round(100*m["similarity"], 1) != 91.3:
                    errors.append("typo score")
            if not ids and "No matching saved reports." not in history:
                errors.append("empty lookup")
            if name == "find_related_spam_reports" and ids and not turn["spam_cites"] and "no clearly related" not in history:
                errors.append("irrelevant candidates")
    if set(REPORT_ENTRY_ID.findall(history)) != cites:
        errors.append("cited case IDs")
    for _, _, result in scans:
        if result.get("status") != "ok":
            continue
        prediction = result["prediction"]
        host = prediction.get("host")
        verdict = prediction.get("label") or prediction.get("decision")
        expected_wording = {
            "scam": "This message looks like a scam.",
            "legitimate": "The model didn’t flag this message as a scam.",
            "open": f"Based on its hostname, {host} looks safe to open.",
            "block": f"The model flagged {host} for phishing.",
            "warn": f"The model returned a phishing warning for {host}.",
        }
        if expected_wording[verdict] not in current:
            errors.append("displayed finding")
    if route == "clarify" and ("?" not in reply or any(host not in reply for host in turn["choices"])):
        errors.append("clarification")
    if route == "clarify" and len(turn["choices"]) == 2 and all(h in reply for h in turn["choices"]):
        if reply.index(turn["choices"][0]) >= reply.index(turn["choices"][1]):
            errors.append("choice order")
    if route == "out_of_scope" and reply != CAPABILITIES:
        errors.append("capabilities")
    positive = any(r.get("prediction", {}).get("label") == "scam" or r.get("prediction", {}).get("decision") == "block"
                   for _, _, r in scans)
    uncertain = any(r["status"] != "ok" or r.get("prediction", {}).get("decision") == "warn" for _, _, r in scans)
    should_save = positive or uncertain
    if bool(data.get("case_id")) != should_save or deltas != (int(route == "analyze"), int(should_save)):
        errors.append("database side effects")
    if route == "analyze" and data.get("assessment") != ("suspicious" if positive else "uncertain" if uncertain else "no_clear_indicators"):
        errors.append("current assessment")
    # Raw proposals and validated dispatches are scored independently. A choice resolved by
    # Python has no raw proposal. The ambiguity guard may correctly clarify a history proposal.
    raw_ok = None
    if proposals:
        p = proposals[-1]
        expected_checks = ({"spam"} if turn["body"] is not None else set()) | ({"phishing"} if turn["urls"] or turn["hosts"] else set())
        raw_ok = p.get("route") == route
        if route in ("analyze", "history"):
            selected = p.get("phishing_targets") or []
            if route == "history":
                selected = list(dict.fromkeys(map(extract_hostname, selected)))
            raw_ok = (raw_ok and set(p.get("checks") or []) == expected_checks
                      and p.get("message_text") == turn["body"]
                      and (selected == (turn["urls"] if route == "analyze" else turn["hosts"])
                           or (p.get("previous_reference") and tool_ok)))
        raw_ok = bool(raw_ok)
    return list(dict.fromkeys(errors)), tool_ok, raw_ok


def counts(store):
    with store.connect() as c:
        r = c.execute("SELECT count(*) AS n,count(saved_at) AS saved FROM investigations").fetchone()
    return r["n"], r["saved"]


def run_trial(item):
    scenario, arm, rep = item
    name = f"eval_{scenario['id'].lower()}_{arm}_{rep}"
    trial = {"arm": arm, "proposals": [], "ledger_ids": []}
    with psycopg.connect(StorageTests.dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE eval_seed").format(sql.Identifier(name)))
        store = InvestigationStore(make_conninfo(StorageTests.dsn, dbname=name))
        token = TRIAL.set({**trial, "store": store})
        try:
            records = []
            with TestClient(main.app, base_url="https://eval.test") as client:
                client.post("/api/access", json={"passcode": os.environ["DEMO_PASSCODE"]}).raise_for_status()
                run = store.create_run()
                for turn in scenario["turns"]:
                    trial["proposals"].clear()
                    trial["ledger_ids"].clear()
                    before = counts(store)
                    start = time.monotonic()
                    resp = client.post("/api/chat", json={"run_id": str(run), "message": turn["prompt"],
                                                           "client_request_id": str(uuid4())})
                    elapsed = time.monotonic()-start
                    data = resp.json()
                    delta = tuple(a-b for a,b in zip(counts(store), before))
                    errors, tools_ok, raw = grade(turn, data, trial["proposals"], delta)
                    records.append({"prompt": turn["prompt"], "expected_route": turn["route"], "seconds": elapsed,
                                    "http": resp.status_code, "result": data, "ledger_ids": list(trial["ledger_ids"]), "raw": list(trial["proposals"]),
                                    "raw_ok": raw, "tools_ok": tools_ok, "db_delta": delta, "errors": errors})
                    if turn["choices"] and resp.is_success:
                        client.get("/api/runs/"+str(run)).raise_for_status()
            return {"id":scenario["id"], "kind":scenario["kind"], "arm":arm, "rep":rep, "turns":records}
        finally:
            TRIAL.reset(token)
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def main_eval():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=["development","final"])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--corpus-dir", type=Path, default=OUT)
    args = parser.parse_args()
    corpus = json.loads((args.corpus_dir/(args.split+".json")).read_text())
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Configure the project API key first")
    # Exclusive output creation prevents accidentally replacing first-attempt measurements.
    with args.output.open("x") as log, patch.dict(os.environ, DEMO_PASSCODE=secrets.token_urlsafe(),
                                                  SESSION_SECRET=secrets.token_urlsafe()):
        StorageTests.setUpClass()
        try:
            with psycopg.connect(StorageTests.dsn, autocommit=True) as conn:
                conn.execute("CREATE DATABASE eval_seed")
            seed_store = InvestigationStore(make_conninfo(StorageTests.dsn, dbname="eval_seed"))
            migrate(seed_store.dsn)
            seed(seed_store)
            # Load both local checkpoints before concurrent requests.
            MESSAGE("Warm up the message classifier.")
            LINK("https://warmup.example")
            main.app.dependency_overrides[main.get_store] = lambda: TRIAL.get()["store"]
            jobs = [(s, arm, rep) for s in corpus for rep in range(1, s["repetitions"]+1) for arm in ("fixed","live")]
            reserve = live_chat.reserve
            def observed_reserve(path, task, size):
                call_id = reserve(path, task, size)
                TRIAL.get()["ledger_ids"].append(call_id)
                return call_id
            with (patch.object(main, "chat_dependencies", dependencies),
                  patch.object(live_chat, "reserve", observed_reserve), ThreadPoolExecutor(max_workers=4) as pool):
                for record in pool.map(run_trial, jobs):
                    log.write(json.dumps(record,ensure_ascii=False,default=str)+"\n")
                    log.flush()
                    print(record["id"], record["arm"], record["rep"], [t["errors"] for t in record["turns"]], flush=True)
        finally:
            main.app.dependency_overrides.pop(main.get_store,None)
            StorageTests.doClassCleanups()

if __name__ == "__main__":
    main_eval()
