"""Shared workspace PostgreSQL storage. Each operation owns a short transaction."""

from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.data import extract_hostname


def migrate(dsn: str, *, reset_private: bool = False) -> None:
    directory = Path(__file__).parent
    with psycopg.connect(dsn) as conn:
        # Serialize schema inspection and creation across simultaneous starts.
        conn.execute("SELECT pg_advisory_xact_lock(606001)")
        private = conn.execute("""
            SELECT EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema() AND table_name = 'runs'
                  AND column_name = 'session_id')
        """).fetchone()[0]
        if private:
            if not reset_private:
                raise RuntimeError("Private schema found. Use the explicit --reset-private migration.")
            conn.execute("DROP TABLE IF EXISTS case_phishing, case_spam, messages, runs")
        if conn.execute("SELECT to_regclass('investigations') IS NULL").fetchone()[0]:
            for name in ("001_investigations.sql", "002_report_tools.sql", "003_split_investigations.sql"):
                conn.execute((directory / name).read_text())
        pending_column = conn.execute("""
            SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema()
                           AND table_name = 'investigations' AND column_name = 'review_checks')
        """).fetchone()[0]
        if pending_column:
            conn.execute("LOCK TABLE investigations, case_spam, case_phishing IN ACCESS EXCLUSIVE MODE")
            with conn.cursor(name="legacy_checks", row_factory=dict_row) as rows:
                rows.execute("""SELECT i.id, i.check_spam, i.accepted_urls, i.review_checks, m.text AS spam_text
                                FROM investigations i JOIN messages m ON m.id = i.source_message_id
                                WHERE i.review_checks <> '{}'::jsonb""")
                for source in rows:
                    for key, result in source["review_checks"].items():
                        insert_model_result(conn, source, key, result)
            conn.execute((directory / "004_direct_model_results.sql").read_text())
        if conn.execute("""SELECT EXISTS (SELECT 1 FROM information_schema.columns
                            WHERE table_schema = current_schema() AND table_name = 'investigations'
                            AND column_name = 'summary')""").fetchone()[0]:
            conn.execute((directory / "005_case_findings.sql").read_text())
        conn.execute((directory / "006_chat_turns.sql").read_text())
        with conn.cursor(name="unindexed_spam") as rows:
            rows.execute("""SELECT s.investigation_id, i.spam_text FROM case_spam s
                            JOIN investigations i ON i.id = s.investigation_id
                            WHERE s.normalized_text IS NULL AND s.result->>'status' = 'ok'
                              AND s.result #>> '{prediction,label}' IN ('spam','scam')""")
            while batch := rows.fetchmany(256):
                with conn.cursor() as updates:
                    updates.executemany("UPDATE case_spam SET normalized_text = %s WHERE investigation_id = %s",
                                        [(normalize_text(text), case_id) for case_id, text in batch])


def normalize_text(text: str) -> str:
    return " ".join(text.lower().split())


def completed_check(result: dict | None) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("status") == "ok":
        return bool(result.get("prediction")) and isinstance(result["prediction"], dict)
    if result.get("status") == "inconclusive":
        return True
    return (result.get("status") in ("error", "unsupported")
            and bool(result.get("reason_code")) and "prediction" not in result)


def insert_model_result(conn, source, key, result):
    """Insert a new result under the parent investigation lock (or migration lock)."""
    if key == "spam":
        if not source["check_spam"]:
            raise ValueError("unexpected_spam_result")
        flagged = result["status"] == "ok" and result["prediction"].get("label") in ("spam", "scam")
        normalized = normalize_text(source["spam_text"]) if flagged else None
        conn.execute("""INSERT INTO case_spam (investigation_id, result, normalized_text)
                        VALUES (%s,%s,%s)""", (source["id"], Jsonb(result), normalized))
    else:
        position = int(key)
        if not 0 <= position < len(source["accepted_urls"]):
            raise ValueError("invalid_link_position")
        url = source["accepted_urls"][position]
        hostname = extract_hostname(url)
        if result["status"] == "ok" and result["prediction"].get("host") != hostname:
            raise ValueError("hostname_mismatch")
        conn.execute("""INSERT INTO case_phishing (investigation_id, link_position, url, hostname, result)
                        VALUES (%s,%s,%s,%s,%s)""", (source["id"], position, url, hostname, Jsonb(result)))


class InvestigationStore:
    def __init__(self, dsn: str):
        self.dsn = dsn

    def connect(self):
        return psycopg.connect(self.dsn, row_factory=dict_row)

    def create_run(self) -> UUID:
        run_id = uuid4()
        with self.connect() as conn:
            conn.execute("INSERT INTO runs (id) VALUES (%s)", (run_id,))
        return run_id

    def list_runs(self):
        with self.connect() as conn:
            return conn.execute("""
                SELECT r.id AS run_id, first_message.preview, r.updated_at FROM runs r
                JOIN LATERAL (
                    SELECT left(text, 90) AS preview FROM messages
                    WHERE run_id = r.id AND role = 'user' ORDER BY id LIMIT 1
                ) first_message ON true ORDER BY r.updated_at DESC, r.id
            """).fetchall()

    def open_chat_run(self, request_id):
        """First-turn retries resolve to the same run, even after a lost response."""
        with self.connect() as conn:
            return conn.execute(
                """INSERT INTO runs (id, opening_request_id) VALUES (%s,%s)
                   ON CONFLICT (opening_request_id) DO UPDATE
                   SET opening_request_id = EXCLUDED.opening_request_id RETURNING id""",
                (uuid4(), request_id),
            ).fetchone()["id"]

    def append_message(self, run_id, role, text, client_request_id, **targets):
        with self.connect() as conn:
            return self._append(conn, run_id, role, text, client_request_id, **targets)

    def _append(self, conn, run_id, role, text, client_request_id, *,
                check_spam=False, accepted_urls=(), spam_text=None, tool_results=(), investigation_id=None):
        if check_spam and spam_text is None:
            spam_text = text
        urls = list(accepted_urls)
        results = list(tool_results)
        run = conn.execute(
            "SELECT id FROM runs WHERE id = %s FOR UPDATE",
            (run_id,),
        ).fetchone()
        if not run:
            raise KeyError("run_not_found")
        previous = conn.execute(
            """SELECT m.*, i.id AS investigation_id, i.spam_text, coalesce(i.check_spam, false) AS check_spam,
                      coalesce(i.accepted_urls, ARRAY[]::text[]) AS accepted_urls
               FROM messages m LEFT JOIN investigations i ON i.source_message_id = m.id
               WHERE m.run_id = %s AND m.role = %s AND m.client_request_id = %s""",
            (run_id, role, client_request_id),
        ).fetchone()
        if previous:
            original_targets = (previous.pop("check_spam"), previous.pop("accepted_urls"), previous.pop("spam_text"))
            if original_targets != (check_spam, urls, spam_text) or (previous["text"], previous["tool_results"]) != (text, results):
                raise ValueError("request_conflict")
            return previous
        row = conn.execute(
            """INSERT INTO messages
               (run_id, role, text, client_request_id, tool_results)
               VALUES (%s,%s,%s,%s,%s) RETURNING *""",
            (run_id, role, text, client_request_id, Jsonb(results)),
        ).fetchone()
        if check_spam or urls:
            investigation_id = self.attach_investigation(conn, run_id, row["id"], spam_text, urls, investigation_id=investigation_id)
        row["investigation_id"] = investigation_id
        conn.execute(
            """UPDATE runs SET updated_at = clock_timestamp() WHERE id = %s""", (run_id,),
        )
        return row

    @staticmethod
    def attach_investigation(conn, run_id, message_id, spam_text, urls, *, investigation_id=None):
        investigation_id = investigation_id or uuid4()
        conn.execute("""INSERT INTO investigations (id, source_message_id, check_spam, accepted_urls, spam_text)
                        VALUES (%s,%s,%s,%s,%s)""",
                     (investigation_id, message_id, spam_text is not None, list(urls), spam_text))
        conn.execute("UPDATE runs SET current_investigation_id = %s WHERE id = %s", (investigation_id, run_id))
        return investigation_id

    def read_run(self, run_id):
        with self.connect() as conn:
            run = conn.execute(
                "SELECT * FROM runs WHERE id = %s FOR SHARE",
                (run_id,),
            ).fetchone()
            if not run:
                raise KeyError("run_not_found")
            run["messages"] = conn.execute(
                "SELECT * FROM messages WHERE run_id = %s ORDER BY id", (run_id,),
            ).fetchall()
            # Older lookup snapshots contain the hostname decision but omit the path.
            # Resolve display labels in one read using the original saved findings.
            phishing_matches = [
                (report["arguments"]["hostname"], match)
                for message in run["messages"] if message["role"] == "assistant"
                for report in message["metadata"].get("response", {}).get("related_reports", [])
                if report["tool"] == "find_related_phishing_reports"
                for match in report["result"].get("matches", [])
            ]
            if phishing_matches:
                ids = list({match["case_id"] for _, match in phishing_matches})
                links = conn.execute("""
                    SELECT investigation_id::text AS case_id, hostname, url,
                           result #>> '{prediction,decision}' AS decision
                    FROM case_phishing WHERE investigation_id = ANY(%s::uuid[])
                    ORDER BY link_position
                """, (ids,)).fetchall()
                urls = {}
                for link in links:
                    urls.setdefault((link["case_id"], link["hostname"], link["decision"]), link["url"])
                for hostname, match in phishing_matches:
                    match["url"] = urls.get((match["case_id"], hostname, match["decision"]))
            return run

    def save_investigation(self, investigation_id, *, assessment,
                           spam_result=None, link_results=(), source_type="user"):
        """Receive trusted adapter outputs. link_results contains ordered (URL, result) pairs."""
        with self.connect() as conn:
            source = self.lock_investigation(conn, investigation_id)
            return self.save_locked(conn, source, assessment, spam_result, link_results, source_type)

    @staticmethod
    def lock_investigation(conn, investigation_id):
        source = conn.execute("""SELECT i.*, m.text FROM investigations i
                                 JOIN messages m ON m.id = i.source_message_id
                                 WHERE i.id = %s FOR UPDATE OF i""",
                              (investigation_id,)).fetchone()
        if not source:
            raise KeyError("investigation_not_found")
        return source

    @staticmethod
    def recorded_results(conn, investigation_id):
        rows = conn.execute("""
            SELECT 'spam' AS key, result FROM case_spam WHERE investigation_id = %s
            UNION ALL
            SELECT link_position::text AS key, result FROM case_phishing WHERE investigation_id = %s
        """, (investigation_id, investigation_id))
        return {row["key"]: row["result"] for row in rows}

    @staticmethod
    def save_locked(conn, source, assessment, spam_result, link_results, source_type="user"):
        """Caller holds the investigation lock until the transaction commits."""
        investigation_id = source["id"]
        if source["saved_at"] is not None:
            return {"status": "ok", "case_id": investigation_id, "already_existed": True}

        links = list(link_results)
        if (source["check_spam"] and not completed_check(spam_result)
                or [url for url, _ in links] != source["accepted_urls"]
                or any(not completed_check(result) for _, result in links)):
            return {"status": "error", "reason_code": "analysis_not_ready"}
        if not source["check_spam"] and spam_result is not None:
            raise ValueError("unexpected_spam_result")
        existing = InvestigationStore.recorded_results(conn, investigation_id)
        supplied = {str(position): result for position, (_, result) in enumerate(links)}
        if source["check_spam"]:
            supplied["spam"] = spam_result
        if any(supplied.get(key) != result for key, result in existing.items()):
            return {"status": "error", "reason_code": "result_conflict"}
        for key, result in supplied.items():
            if key not in existing:
                insert_model_result(conn, source, key, result)
        return InvestigationStore.mark_saved(conn, investigation_id, assessment, source_type)

    @staticmethod
    def mark_saved(conn, investigation_id, assessment, source_type):
        conn.execute(
            """UPDATE investigations SET assessment = %s, source_type = %s,
               saved_at = clock_timestamp() WHERE id = %s""",
            (assessment, source_type, investigation_id),
        )
        return {"status": "ok", "case_id": investigation_id, "already_existed": False}

    def list_cases(self):
        with self.connect() as conn:
            return conn.execute("""
                SELECT case_id, preview, assessment, source_type, created_at FROM saved_case_previews
                ORDER BY created_at DESC, source_message_id DESC LIMIT 50
            """).fetchall()

    def read_case(self, case_id):
        with self.connect() as conn:
            case = conn.execute(
                """SELECT i.id AS case_id, i.source_message_id, m.run_id, m.text,
                          v.preview, i.spam_text, i.assessment, i.source_type, i.saved_at, i.related_reports,
                          s.result AS spam_result
                   FROM investigations i JOIN messages m ON m.id = i.source_message_id
                   JOIN saved_case_previews v ON v.case_id = i.id
                   LEFT JOIN case_spam s ON s.investigation_id = i.id
                   WHERE i.id = %s AND i.saved_at IS NOT NULL""",
                (case_id,),
            ).fetchone()
            if not case:
                raise KeyError("case_not_found")
            case["links"] = conn.execute(
                """SELECT link_position, url, hostname, result FROM case_phishing
                   WHERE investigation_id = %s ORDER BY link_position""", (case_id,),
            ).fetchall()
            return case
