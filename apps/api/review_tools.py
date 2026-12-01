"""Plan 6 tools bound by the backend to one shared-workspace investigation."""

from functools import wraps
from heapq import nsmallest
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from rapidfuzz.distance import Levenshtein

from apps.api.db.storage import InvestigationStore, completed_check, insert_model_result, normalize_text
from src.data import extract_hostname


def database_tool(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except psycopg.Error:
            return {"status": "error", "reason_code": "database_unavailable", "retryable": True}
        except KeyError as exc:
            if exc.args != ("investigation_not_found",):
                raise
            return {"status": "error", "reason_code": "investigation_not_found"}
    return wrapped


def assessment_for(spam, links):
    outcomes = []
    if spam is not None:
        label = spam.get("prediction", {}).get("label") if spam["status"] == "ok" else None
        outcomes.append({"spam": "suspicious", "scam": "suspicious", "legitimate": "clear"}.get(label, "uncertain"))
    for _, result in links:
        decision = result.get("prediction", {}).get("decision") if result["status"] == "ok" else None
        outcomes.append({"block": "suspicious", "open": "clear"}.get(decision, "uncertain"))
    if "suspicious" in outcomes:
        return "suspicious"
    if "uncertain" in outcomes:
        return "uncertain"
    return "no_clear_indicators"


def _rank_spam_candidates(rows, query):
    for row in rows:
        length = max(len(query), row["normalized_length"])
        distance = row["distance"]
        if distance is None:
            distance = Levenshtein.distance(query, row["long_text"], score_cutoff=length // 10)
        if distance * 10 <= length:
            # Rank before rounding. Lengths are bounded by the 10,000-character input contract.
            similarity = (length - distance) / length
            key = (-similarity, -row["saved_at"].timestamp(), row["case_id"])
            yield key, {
                "case_id": row["case_id"], "text": row["spam_text"], "assessment": row["assessment"],
                "source_type": row["source_type"], "spam_label": row["spam_label"], "similarity": similarity,
                "match_reason": "exact_normalized_text" if distance == 0 else "similar_text",
            }


def lookup_requests(text, hostnames):
    """The required searches, in stable order, with their persisted arguments."""
    requests = []
    if text is not None:
        requests.append(("find_related_spam_reports", {"text": text, "limit": 10}))
    for host in dict.fromkeys(hostnames):
        requests.append(("find_related_phishing_reports", {"hostname": host, "limit": 5}))
    return requests


class ReviewTools:
    """Only the two find methods and save_case are exposed to the agent.

    The backend binds the ID and explicit-save intent and records actual adapter outputs.
    An unbound instance can search history. It cannot create a case.
    """
    def __init__(self, store: InvestigationStore, investigation_id: UUID | None = None, *,
                 save_requested: bool = False, defer_save: bool = False, exclude_id: UUID | None = None):
        self.store = store
        self.investigation_id = investigation_id
        self.save_requested = save_requested
        self.defer_save = defer_save
        self.exclude_id = investigation_id or exclude_id

    def _lookup(self, tool, arguments, search):
        with self.store.connect() as conn:
            source = None
            if self.investigation_id is not None:
                source = self.store.lock_investigation(conn, self.investigation_id)
                for item in source["related_reports"]:
                    if item["tool"] == tool and item.get("arguments") == arguments:
                        return item["result"]
            try:
                # Roll back a failed search before committing its error snapshot.
                with conn.transaction():
                    response = {"status": "ok", **search(conn)}
            except psycopg.Error:
                response = {"status": "error", "reason_code": "lookup_failed", "retryable": True}
            if source and source["saved_at"] is None:
                snapshot = {"tool": tool, "arguments": arguments, "result": response}
                conn.execute("UPDATE investigations SET related_reports = related_reports || %s WHERE id = %s",
                             (Jsonb([snapshot]), source["id"]))
            return response

    @database_tool
    def find_related_phishing_reports(self, hostname: str, limit: int = 5, *, normalized: bool = False) -> dict:
        """Return the most recent distinct cases that warned about or blocked this host."""
        # Router history targets and executor lookup arguments are already canonical.
        # Stripping "www." a second time would change hosts such as www.www.example.com.
        if not isinstance(hostname, str):
            return {"status": "error", "reason_code": "invalid_input"}
        host = hostname if normalized else extract_hostname(hostname)
        if not host or type(limit) is not int or limit < 1:
            return {"status": "error", "reason_code": "invalid_input"}
        limit = min(limit, 5)

        def search(conn):
            rows = conn.execute("""
                SELECT i.id::text AS case_id, i.assessment, i.source_type,
                       'exact_hostname' AS match_reason,
                       CASE WHEN bool_or(p.result #>> '{prediction,decision}' = 'block')
                            THEN 'block' ELSE 'warn' END AS decision
                FROM case_phishing p JOIN investigations i ON i.id = p.investigation_id
                WHERE p.hostname = %s AND p.result->>'status' = 'ok'
                  AND p.result #>> '{prediction,decision}' IN ('warn','block')
                  AND i.saved_at IS NOT NULL AND i.id IS DISTINCT FROM %s
                GROUP BY i.id ORDER BY i.saved_at DESC, i.id ASC LIMIT %s
            """, (host, self.exclude_id, limit)).fetchall()
            return {"hostname": host, "matches": rows}

        return self._lookup("find_related_phishing_reports", {"hostname": host, "limit": limit}, search)

    @database_tool
    def find_related_spam_reports(self, text: str, limit: int = 10) -> dict:
        """Return up to ten flagged spam candidates with at least 90% text similarity.

        Compare each returned body with the query before citing it as related.
        The score measures wording. A small edit can reverse the requested action.
        """
        if not isinstance(text, str) or len(text) > 10000 or type(limit) is not int or limit < 1:
            return {"status": "error", "reason_code": "invalid_input"}
        query = normalize_text(text)
        if not query:
            return {"status": "error", "reason_code": "invalid_input"}
        limit = min(limit, 10)
        size = len(query)

        def search(conn):
            with conn.cursor(name="spam_candidates") as rows:
                rows.itersize = 128
                rows.execute("""
                    SELECT i.id::text AS case_id, i.saved_at, i.spam_text,
                           i.assessment, i.source_type, s.normalized_length, s.result #>> '{prediction,label}' AS spam_label,
                           CASE WHEN greatest(s.normalized_length, %(size)s) <= 255 THEN
                               levenshtein_less_equal(s.normalized_text, %(query)s,
                                                      greatest(s.normalized_length, %(size)s) / 10)
                           END AS distance,
                           CASE WHEN greatest(s.normalized_length, %(size)s) > 255
                                THEN s.normalized_text END AS long_text
                    FROM case_spam s JOIN investigations i ON i.id = s.investigation_id
                    WHERE s.normalized_length BETWEEN %(minimum)s AND %(maximum)s
                      AND s.result->>'status' = 'ok' AND s.result #>> '{prediction,label}' IN ('spam','scam')
                      AND i.saved_at IS NOT NULL AND i.id IS DISTINCT FROM %(exclude)s
                """, {"size": size, "query": query, "minimum": (9 * size + 9) // 10,
                      "maximum": 10 * size // 9, "exclude": self.exclude_id})
                best = nsmallest(limit, _rank_spam_candidates(rows, query), key=lambda item: item[0])
            return {"matches": [match for _, match in best]}

        return self._lookup("find_related_spam_reports", {"text": text, "limit": limit}, search)

    def record_spam_result(self, text: str, result: dict) -> dict:
        """Backend hook after analyze_message returns, including real failures."""
        return self._review(check="spam", target=text, result=result)

    def record_phishing_result(self, position: int, url: str, result: dict) -> dict:
        """Backend hook after analyze_url returns for a zero-based accepted link position."""
        return self._review(check="link", position=position, target=url, result=result)

    def save_case(self) -> dict:
        """Apply the bound save policy using findings already recorded by the backend."""
        return self._review()

    @database_tool
    def _review(self, *, check=None, position=None, target=None, result=None):
        if not self.investigation_id:
            return {"status": "error", "reason_code": "analysis_not_ready"}
        with self.store.connect() as conn:
            source = self.store.lock_investigation(conn, self.investigation_id)
            if source["saved_at"] is not None:
                return {"status": "ok", "case_id": str(self.investigation_id), "already_existed": True,
                        "assessment": source["assessment"]}
            checks = self.store.recorded_results(conn, source["id"])
            urls = source["accepted_urls"]
            if check:
                if not completed_check(result):
                    return {"status": "error", "reason_code": "invalid_result"}
                if check == "spam":
                    valid = source["check_spam"] and target == source["spam_text"]
                    key = "spam"
                else:
                    valid = (type(position) is int and 0 <= position < len(urls) and urls[position] == target
                             and (result["status"] != "ok"
                                  or result["prediction"].get("host") == extract_hostname(target)))
                    key = str(position)
                if not valid:
                    return {"status": "error", "reason_code": "target_mismatch"}
                if key in checks and checks[key] != result:
                    return {"status": "error", "reason_code": "result_conflict"}
                if key not in checks:
                    insert_model_result(conn, source, key, result)
                    checks[key] = result
                if self.defer_save:
                    return {"status": "ok"}

            spam = checks.get("spam")
            if ((source["check_spam"] and spam is None)
                    or any(str(i) not in checks for i in range(len(urls)))):
                return {"status": "error", "reason_code": "analysis_not_ready"}
            links = [(url, checks[str(i)]) for i, url in enumerate(urls)]
            if self.defer_save:
                expected = lookup_requests(source["spam_text"], map(extract_hostname, urls))
                if any(not any(item["tool"] == tool and item.get("arguments") == args
                               for item in source["related_reports"]) for tool, args in expected):
                    return {"status": "error", "reason_code": "analysis_not_ready"}
            assessment = assessment_for(spam, links)
            if assessment == "no_clear_indicators" and not self.save_requested:
                return {"status": "ok", "assessment": assessment, "case_id": None}
            receipt = self.store.mark_saved(conn, source["id"], assessment, source["source_type"])
            return {**receipt, "assessment": assessment, "case_id": str(receipt["case_id"])}
