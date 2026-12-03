"""Acceptance checks on a private PostgreSQL 16 cluster, including a real restart."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from threading import Barrier
from unittest.mock import Mock, call, patch
from uuid import uuid4

try:
    import psycopg
except ModuleNotFoundError as exc:
    if exc.name != "psycopg":
        raise
    raise unittest.SkipTest("Install the API requirements to run storage tests") from exc

from psycopg.conninfo import make_conninfo

from apps.api.db.storage import InvestigationStore, migrate
from apps.api.request_router import Clarification, RouteDecision, RunContext, route_request
from apps.api.route_executor import execute_route
from tests.fixtures.chat import fixture_answer, fixture_dependencies, fixture_router

URLS = ("https://www.Example.invalid/login", "https://example.invalid/reset")
SPAM = {"status": "ok", "model_version": "spam-fixture", "prediction": {"label": "spam"}}
PHISHING = {"status": "ok", "model_version": "link-fixture", "prediction": {
    "host": "example.invalid", "decision": "warn", "score": 0.7, "reasons": ["fixture"]}}
ERROR = {"status": "error", "reason_code": "model_unavailable", "message": "Fixture error"}


class StorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # PATH supports local installs. Ubuntu installs versioned server binaries here.
        pg_ctl = shutil.which("pg_ctl") or "/usr/lib/postgresql/16/bin/pg_ctl"
        if not Path(pg_ctl).exists():
            raise unittest.SkipTest("PostgreSQL 16 server binaries required")
        version = subprocess.check_output([pg_ctl, "--version"], text=True)
        if " 16." not in version:
            raise unittest.SkipTest("Put PostgreSQL 16 bin first on PATH")
        cls.pg_ctl = pg_ctl
        root = tempfile.TemporaryDirectory(prefix="plan6-", dir="/tmp")
        cls.addClassCleanup(root.cleanup)
        cls.cluster = Path(root.name) / "data"
        cls.log = Path(root.name) / "postgres.log"
        subprocess.run([Path(pg_ctl).with_name("initdb"), "-D", cls.cluster, "-U", "tester",
                        "--auth=trust", "--no-locale", "--encoding=UTF8"], check=True,
                       stdout=subprocess.DEVNULL)
        # Only this private directory exposes a socket. No TCP port or dev volume is used.
        with (cls.cluster / "postgresql.conf").open("a") as config:
            config.write(f"\nlisten_addresses = ''\nunix_socket_directories = '{root.name}'\nport = 5432\n")
        cls.control("start")
        cls.addClassCleanup(cls.control, "stop")
        cls.dsn = make_conninfo(host=root.name, port=5432, dbname="postgres", user="tester")
        migrate(cls.dsn)
        migrate(cls.dsn)
        cls.store = InvestigationStore(cls.dsn)

    @classmethod
    def control(cls, action):
        process = subprocess.run([cls.pg_ctl, "-D", cls.cluster, "-l", cls.log, "-w", action],
                                 capture_output=True, text=True)
        if process.returncode:
            log = cls.log.read_text() if cls.log.exists() else ""
            raise RuntimeError(f"{process.stderr}\n{log}")

    def setUp(self):
        self.enterContext(patch.dict("os.environ", OPENAI_API_KEY=""))
        self.run = self.store.create_run()

    def message(self, text, **targets):
        return self.store.append_message(self.run, "user", text, str(uuid4()), **targets)

    def save(self, investigation, spam=None, links=()):
        return self.store.save_investigation(investigation, spam_result=spam,
                                             link_results=links, assessment="uncertain")

    def counts(self, message_id):
        with psycopg.connect(self.dsn) as conn:
            return conn.execute("""
                SELECT (SELECT count(*) FROM case_spam s JOIN investigations i ON i.id = s.investigation_id WHERE i.source_message_id = %s),
                       (SELECT count(*) FROM case_phishing p JOIN investigations i ON i.id = p.investigation_id WHERE i.source_message_id = %s)
            """, (message_id, message_id)).fetchone()

    def test_general_question_and_shared_run_history(self):
        request = str(uuid4())
        question = self.store.append_message(self.run, "user", "What is phishing?", request)
        reply = self.store.append_message(self.run, "assistant", "A type of deception.", request)
        replay = self.store.append_message(self.run, "user", "What is phishing?", request)
        self.assertEqual(replay["id"], question["id"])
        with self.assertRaisesRegex(ValueError, "request_conflict"):
            self.store.append_message(self.run, "user", "Changed input", request)
        self.assertIsNone(question["investigation_id"])
        self.assertEqual(self.counts(question["id"]), (0, 0))
        self.assertEqual([m["id"] for m in self.store.read_run(self.run)["messages"]],
                         [question["id"], reply["id"]])
        with self.assertRaises(KeyError):
            self.store.read_run(uuid4())
        with self.assertRaises(KeyError):
            self.store.append_message(uuid4(), "user", "Follow-up", str(uuid4()))

    def test_distinct_investigations_and_follow_up(self):
        text = self.message("A prize awaits", check_spam=True)
        first = text["investigation_id"]
        self.save(first, SPAM)
        link = self.message(URLS[0], accepted_urls=URLS[:1])
        second = link["investigation_id"]
        self.message("Save this")
        with self.assertRaises(KeyError):
            self.store.save_investigation(uuid4(), assessment="uncertain")
        self.save(second, links=[(URLS[0], PHISHING)])
        self.assertNotEqual(first, second)
        self.assertEqual(self.store.read_run(self.run)["current_investigation_id"], second)
        self.assertEqual(self.counts(text["id"]), (1, 0))
        self.assertEqual(self.counts(link["id"]), (0, 1))
        self.assertEqual(self.store.read_case(first)["spam_result"], SPAM)
        self.assertIsNone(self.store.read_case(second)["spam_result"])
        with self.assertRaises(KeyError):
            self.store.read_case(uuid4())

    def test_mixed_case_survives_database_restart(self):
        original = "Please visit " + " and ".join(URLS)
        message = self.message(original, check_spam=True, accepted_urls=URLS)
        receipt = self.save(message["investigation_id"], SPAM, zip(URLS, [PHISHING, ERROR]))
        case_id = receipt["case_id"]
        before = self.store.read_case(case_id)
        self.control("restart")
        after = self.store.read_case(case_id)
        self.assertEqual(before, after)
        self.assertEqual(after["text"], original)
        self.assertEqual(after["spam_result"], SPAM)
        self.assertNotIn("status", after)
        self.assertIsNotNone(after["saved_at"])
        self.assertEqual([(r["link_position"], r["url"], r["hostname"], r["result"])
                          for r in after["links"]],
                         [(0, URLS[0], "example.invalid", PHISHING),
                          (1, URLS[1], "example.invalid", ERROR)])
        self.assertEqual(self.counts(message["id"]), (1, 2))

    def test_missing_check_then_rollback_then_retry(self):
        message = self.message("Inspect both " + " ".join(URLS), check_spam=True, accepted_urls=URLS)
        investigation = message["investigation_id"]
        for spam, links in [(None, zip(URLS, [PHISHING, ERROR])), (SPAM, [(URLS[0], ERROR)]),
                            (SPAM, zip(URLS, [PHISHING, {}]))]:
            result = self.save(investigation, spam, links)
            self.assertEqual(result["reason_code"], "analysis_not_ready")
        # Failure on the second link happens after both the spam and first link insert.
        invalid = dict(PHISHING, prediction=dict(PHISHING["prediction"], host="wrong.invalid"))
        with self.assertRaisesRegex(ValueError, "hostname_mismatch"):
            self.save(investigation, SPAM, zip(URLS, [PHISHING, invalid]))
        self.assertEqual(self.counts(message["id"]), (0, 0))
        with self.assertRaises(KeyError):
            self.store.read_case(investigation)
        self.assertFalse(self.save(investigation, SPAM, zip(URLS, [PHISHING, ERROR]))["already_existed"])

    def test_concurrent_saves_and_lost_reply(self):
        message = self.message("Check " + URLS[0], check_spam=True, accepted_urls=URLS[:1])
        investigation = message["investigation_id"]
        barrier = Barrier(2)

        def caller(_):
            barrier.wait(timeout=10)
            return self.save(investigation, SPAM, [(URLS[0], PHISHING)])

        with ThreadPoolExecutor(max_workers=2) as workers:
            receipts = list(workers.map(caller, range(2)))
        self.assertEqual({r["case_id"] for r in receipts}, {investigation})
        self.assertCountEqual([r["already_existed"] for r in receipts], [True, False])
        self.assertTrue(self.save(investigation, ERROR, [(URLS[0], ERROR)])["already_existed"])
        saved = self.store.read_case(investigation)
        self.assertEqual((saved["spam_result"], saved["links"][0]["result"]),
                         (SPAM, PHISHING))
        self.assertEqual(self.counts(message["id"]), (1, 1))

    def test_explicit_reset_and_shared_history_after_restart(self):
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("CREATE DATABASE private_demo")
        dsn = make_conninfo(self.dsn, dbname="private_demo")
        # Build the earlier schema and populate every table, including mixed findings.
        from apps.api.db import storage
        schema = Path(storage.__file__).with_name("001_investigations.sql").read_text()
        old_id = uuid4()
        with psycopg.connect(dsn) as conn:
            conn.execute(schema.replace("opening_request_id text UNIQUE", "session_id uuid NOT NULL"))
            conn.execute("INSERT INTO runs (id, session_id) VALUES (%s,%s)", (old_id, uuid4()))
            investigation = uuid4()
            source = conn.execute("""INSERT INTO messages
                (run_id, role, text, client_request_id, investigation_id, check_spam, accepted_urls)
                VALUES (%s,'user','old private text','r',%s,true,%s) RETURNING id""",
                (old_id, investigation, list(URLS[:1]))).fetchone()[0]
            conn.execute("INSERT INTO case_spam VALUES (%s,%s,'{}')", (investigation, source))
            conn.execute("INSERT INTO case_phishing VALUES (%s,0,%s,%s,'example.invalid','{}')",
                         (investigation, source, URLS[0]))
        with self.assertRaisesRegex(RuntimeError, "Private schema"):
            migrate(dsn)
        migrate(dsn, reset_private=True)
        fresh = InvestigationStore(dsn)
        with psycopg.connect(dsn) as conn:
            self.assertEqual(conn.execute("""SELECT (SELECT count(*) FROM runs),
                (SELECT count(*) FROM messages), (SELECT count(*) FROM case_spam),
                (SELECT count(*) FROM case_phishing)""").fetchone(), (0, 0, 0, 0))
        new_id = fresh.open_chat_run("first")
        fresh.append_message(new_id, "user", "Shared hello", "first")
        fresh.append_message(new_id, "assistant", "Setup reply", "first")
        self.control("restart")
        migrate(dsn, reset_private=True)
        self.assertEqual([r["run_id"] for r in fresh.list_runs()], [new_id])
        self.assertEqual([m["text"] for m in fresh.read_run(new_id)["messages"]], ["Shared hello", "Setup reply"])

    @patch("apps.api.main.chat_dependencies", fixture_dependencies)
    def test_authenticated_shared_workspace(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from apps.api.main import app, get_store
        from apps.api.access import COOKIE, LIFETIME, signature
        import time

        app.dependency_overrides[get_store] = lambda: self.store
        self.addCleanup(app.dependency_overrides.pop, get_store)
        with patch.dict("os.environ", DEMO_PASSCODE="test-password", SESSION_SECRET="test-signing-key"), \
                TestClient(app, base_url="https://team.test") as a, TestClient(app, base_url="https://team.test") as b:
            credentials = {"passcode": "test-password"}
            first = {"message": "First line of a shared run", "client_request_id": str(uuid4())}
            for path in ("access", "runs", f"runs/{self.run}", "cases", f"cases/{uuid4()}", "health/db"):
                self.assertEqual(a.get("/api/" + path).status_code, 401)
            self.assertEqual(a.post("/api/chat", json=first).status_code, 401)
            self.assertEqual(a.post("/api/access", json=credentials, headers={"Origin": "https://other.test"}).status_code, 403)
            for client in (a, b):
                login = client.post("/api/access", json=credentials)
                self.assertEqual(login.status_code, 200)
                cookie = login.headers["set-cookie"]
                for flag in ("HttpOnly", "SameSite=lax", "Secure", f"Max-Age={LIFETIME}"):
                    self.assertIn(flag, cookie)
            self.assertNotEqual(a.cookies[COOKIE], b.cookies[COOKIE])
            run = a.post("/api/chat", json=first).json()["run_id"]
            self.assertEqual(a.post("/api/chat", json=first).json()["run_id"], run)
            self.assertEqual(a.post("/api/chat", json=dict(first, message="changed")).status_code, 409)
            other = a.post("/api/chat", json=dict(first, client_request_id=str(uuid4()))).json()["run_id"]
            self.assertEqual(b.get("/api/runs").json()["runs"][0]["run_id"], other)
            self.assertEqual(len(b.get("/api/runs/" + run).json()["messages"]), 2)
            follow_up = dict(run_id=run, message="Second browser", client_request_id=str(uuid4()))
            self.assertEqual(b.post("/api/chat", json=follow_up).status_code, 200)
            latest = b.get("/api/runs").json()["runs"][0]
            self.assertEqual((latest["run_id"], latest["preview"]), (run, first["message"]))
            self.assertEqual(a.get("/api/runs/" + run).json()["messages"][2]["content"], "Second browser")
            self.assertEqual(a.delete("/api/access").status_code, 200)
            self.assertEqual(a.get("/api/runs").status_code, 401)
            self.assertEqual(b.get("/api/health/db").status_code, 200)
            expired = f"{int(time.time()) - 1}.expired"
            a.cookies.set(COOKIE, f"{expired}.{signature(expired)}")
            self.assertEqual(a.get("/api/runs").status_code, 401)
            a.cookies.set(COOKIE, str(int(time.time()) + LIFETIME) + ".forged.bad")
            self.assertEqual(a.get("/api/runs").status_code, 401)
            with patch("apps.api.access._failures", {}):
                for _ in range(5):
                    self.assertEqual(a.post("/api/access", json={"passcode": "wrong"}).status_code, 401)
                limited = a.post("/api/access", json=credentials)
                self.assertEqual(limited.status_code, 429)
                self.assertGreater(int(limited.headers["Retry-After"]), 0)
                with patch("apps.api.access.time.monotonic", return_value=time.monotonic() + 61):
                    self.assertEqual(a.post("/api/access", json=credentials).status_code, 200)

    def test_versioned_demo_history(self):
        from apps.api.db.seed_demo import EXAMPLES, seed
        from apps.api.review_tools import ReviewTools

        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("CREATE DATABASE demo_history")
        dsn = make_conninfo(self.dsn, dbname="demo_history")
        migrate(dsn)
        store = InvestigationStore(dsn)
        tools = ReviewTools(store)
        self.assertEqual(seed(store), len(EXAMPLES))
        before = store.list_cases()
        self.assertEqual(seed(store), 0)
        self.assertEqual(store.list_cases(), before)
        self.assertEqual(len(before), len(EXAMPLES))
        self.assertTrue(all(case["source_type"] == "demo" for case in before))
        hosts = tools.find_related_phishing_reports("www.parcel-notice.example")["matches"]
        self.assertCountEqual([m["decision"] for m in hosts], ["block", "warn"])
        self.assertEqual(len(tools.find_related_phishing_reports("help.parcel-notice.example")["matches"]), 1)
        self.assertEqual(tools.find_related_phishing_reports("unused.example")["matches"], [])
        prize, = tools.find_related_spam_reports("claims yours free prize")["matches"]
        self.assertEqual(round(100 * prize["similarity"], 1), 91.3)
        self.assertEqual((prize["source_type"], prize["spam_label"]), ("demo", "scam"))
        mixed_id = next(m["case_id"] for m in hosts if m["decision"] == "block")
        mixed = store.read_case(mixed_id)
        self.assertEqual(mixed["spam_result"]["prediction"]["label"], "scam")
        messages = store.read_run(mixed["run_id"])["messages"]
        self.assertEqual(messages[-1]["metadata"]["response"]["case_id"], mixed_id)

    @patch("apps.api.main.chat_dependencies", fixture_dependencies)
    def test_saved_case_routes(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from apps.api.main import app, get_store

        # An empty database lets us check both the first visit and the 50-case boundary.
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("CREATE DATABASE case_api")
        dsn = make_conninfo(self.dsn, dbname="case_api")
        migrate(dsn)
        store = InvestigationStore(dsn)
        app.dependency_overrides[get_store] = lambda: store
        self.addCleanup(app.dependency_overrides.pop, get_store)
        with patch.dict("os.environ", DEMO_PASSCODE="fixture", SESSION_SECRET="test-key"), \
                TestClient(app, base_url="https://team.test") as client:
            self.assertEqual(client.post("/api/access", json={"passcode": "fixture"}).status_code, 200)
            run_id = client.post("/api/chat", json={"message": "Hello", "client_request_id": "one"}).json()["run_id"]
            self.assertEqual(client.get(f"/api/runs/{run_id}").json()["messages"][0]["content"], "Hello")
            self.assertEqual(client.get("/api/cases").json(), {"cases": []})

            def start(text, **targets):
                return store.append_message(run_id, "user", text, str(uuid4()), **targets)["investigation_id"]

            mixed_text = "Check " + " and ".join(URLS)
            mixed = start(mixed_text, check_spam=True, accepted_urls=URLS)
            self.assertEqual(client.get(f"/api/cases/{mixed}").status_code, 404)
            self.assertEqual(client.get(f"/api/cases/{uuid4()}").status_code, 404)
            self.assertEqual(client.get("/api/cases/not-a-uuid").status_code, 422)
            store.save_investigation(mixed, assessment="uncertain", source_type="demo",
                                     spam_result=SPAM, link_results=zip(URLS, [PHISHING, ERROR]))
            summary, = client.get("/api/cases").json()["cases"]
            self.assertEqual(summary, {"case_id": str(mixed), "preview": mixed_text[:90] + " · spam",
                                       "assessment": "uncertain", "source_type": "demo",
                                       "created_at": summary["created_at"]})
            detail = client.get(f"/api/cases/{mixed}").json()
            self.assertEqual(detail, {**summary, "run_id": run_id, "original_text": mixed_text, "related_reports": [], "input": {"text": mixed_text, "urls": list(URLS)},
                                      "tool_results": [{"tool": "analyze_message", "result": SPAM},
                                                       {"tool": "analyze_url", "result": PHISHING},
                                                       {"tool": "analyze_url", "result": ERROR}]})

            link = start(URLS[0], accepted_urls=URLS[:1])
            store.save_investigation(link, assessment="uncertain", link_results=[(URLS[0], ERROR)])
            detail = client.get(f"/api/cases/{link}").json()
            self.assertEqual(detail["input"], {"text": None, "urls": [URLS[0]]})
            self.assertEqual(detail["tool_results"], [{"tool": "analyze_url", "result": ERROR}])
            expected_ids = []
            for n in range(50):
                text_id = start(f"Message {n}", check_spam=True)
                store.save_investigation(text_id, assessment="suspicious", spam_result=SPAM)
                expected_ids.append(str(text_id))
            listing = client.get("/api/cases").json()["cases"]
            self.assertEqual([item["case_id"] for item in listing], expected_ids[::-1])
            detail = client.get(f"/api/cases/{expected_ids[-1]}").json()
            self.assertEqual(detail["source_type"], "user")
            self.assertEqual(detail["input"], {"text": "Message 49", "urls": []})
            self.assertEqual(detail["tool_results"], [{"tool": "analyze_message", "result": SPAM}])
            self.assertEqual(client.get(f"/api/cases/{mixed}").status_code, 200)
            client.delete("/api/access")
            self.assertEqual(client.get(f"/api/cases/{mixed}").status_code, 401)

    def test_flagged_hostname_reports(self):
        from apps.api.review_tools import ReviewTools
        lookup = ReviewTools(self.store)
        host = "host-reports.invalid"

        def save_links(entries):
            pairs = []
            for i, (hostname, decision) in enumerate(entries):
                url = f"https://{hostname}/{i}"
                result = ERROR if decision == "error" else dict(
                    PHISHING, prediction=dict(PHISHING["prediction"], host=hostname, decision=decision))
                pairs.append((url, result))
            msg = self.message("Hostname fixture", check_spam=True, accepted_urls=[url for url, _ in pairs])
            case_id = msg["investigation_id"]
            self.store.save_investigation(case_id, assessment="suspicious",
                                          source_type="demo", spam_result=SPAM, link_results=pairs)
            return case_id

        ids = [save_links([(host, "warn")]) for _ in range(5)]
        ids.append(save_links([(host, "warn"), (host, "block")]))
        save_links([(host, "open"), ("sub." + host, "block")])
        save_links([(host, "error")])
        result = lookup.find_related_phishing_reports("www.HOST-reports.invalid", 100)
        self.assertEqual(result["hostname"], host)
        self.assertEqual([m["case_id"] for m in result["matches"]], [str(i) for i in ids[::-1][:5]])
        self.assertEqual(result["matches"][0]["decision"], "block")
        self.assertEqual(result["matches"][0]["source_type"], "demo")
        self.assertEqual(result["matches"][0]["match_reason"], "exact_hostname")
        other = ReviewTools(self.store, ids[-1]).find_related_phishing_reports(host, 1)
        self.assertEqual(other["matches"][0]["case_id"], str(ids[-2]))
        self.assertEqual(lookup.find_related_phishing_reports("other-host.invalid")["matches"], [])

    def test_ranked_spam_reports_and_backfill(self):
        from apps.api.review_tools import ReviewTools
        lookup = ReviewTools(self.store)

        def seed(text, result=SPAM):
            investigation = self.message(text, check_spam=True)["investigation_id"]
            self.save(investigation, result)
            return str(investigation)

        body = "claim your free prize"
        original = f"Is this spam? “{body}”"
        predictor = Mock(return_value=SPAM)
        receipt = execute_route(RouteDecision("analyze", ("spam",), body), store=self.store,
                                run_id=self.run, user_text=original, client_request_id="quoted",
                                spam_predictor=predictor)
        close = receipt["case_id"]
        predictor.assert_called_once_with(body)
        self.assertEqual(receipt["related_reports"][0]["arguments"]["text"], body)
        case = self.store.read_case(close)
        self.assertEqual((case["text"], case["spam_text"]), (original, body))
        with self.store.connect() as conn:
            size = conn.execute("SELECT normalized_length FROM case_spam WHERE investigation_id = %s",
                                (close,)).fetchone()["normalized_length"]
            self.assertEqual(size, len(body))
        seed("z" * len(body))
        query = "claims yours free prize"
        exact = seed("  CLAIMS\tYOURS  FREE PRIZE ")
        seed(query, {"status": "ok", "prediction": {"label": "legitimate"}})
        seed(query, ERROR)
        with psycopg.connect(self.dsn) as conn:
            conn.execute("UPDATE case_spam SET normalized_text = NULL WHERE investigation_id = %s", (close,))
        migrate(self.dsn)
        matches = lookup.find_related_spam_reports(query)["matches"]
        self.assertEqual([m["case_id"] for m in matches], [exact, close])
        self.assertEqual(matches[0]["match_reason"], "exact_normalized_text")
        self.assertEqual(matches[1]["match_reason"], "similar_text")
        self.assertAlmostEqual(matches[1]["similarity"], 21 / 23)
        excluded = ReviewTools(self.store, exact).find_related_spam_reports(query)
        self.assertEqual([m["case_id"] for m in excluded["matches"]], [close])

        boundary = seed("123456789x")
        seed("12345678xx")
        self.assertEqual(lookup.find_related_spam_reports("1234567890")["matches"][0]["case_id"], boundary)
        self.assertEqual([m["similarity"] for m in lookup.find_related_spam_reports("1234567890")["matches"]], [0.9])
        self.assertEqual(lookup.find_related_spam_reports("Unrelated")["matches"], [])

        query = "x" * 255
        long = seed(query + "z")
        old_exact = seed(query)
        newer = [seed(query[:-1] + suffix) for suffix in "abcdefghijkl"]
        # Last-created rows are weaker; exact and 255/256 still win.
        ranked = lookup.find_related_spam_reports(query, limit=42)["matches"]
        self.assertEqual([m["case_id"] for m in ranked], [old_exact, long] + newer[::-1][:8])
        self.assertEqual(lookup.find_related_spam_reports(query + "z", 1)["matches"][0]["case_id"], long)
        with psycopg.connect(self.dsn) as conn:
            conn.execute("UPDATE investigations SET saved_at = '2026-01-01' WHERE id = ANY(%s::uuid[])",
                         (newer,))
        ranked = lookup.find_related_spam_reports(query)["matches"]
        self.assertEqual([m["case_id"] for m in ranked[2:]], sorted(newer)[:8])
        exact_long = seed("j" * 1000)
        self.assertEqual(lookup.find_related_spam_reports("j" * 900 + "k" * 100)["matches"][0]["case_id"], exact_long)
        self.assertEqual(lookup.find_related_spam_reports("j" * 899 + "k" * 101)["matches"], [])

    def test_review_tool_policy_and_snapshots(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from apps.api.main import app, get_store
        from apps.api.review_tools import ReviewTools

        text = "Review this attached link " + URLS[0]
        similar = self.message(text, check_spam=True)["investigation_id"]
        self.save(similar, SPAM)
        prior = self.message(URLS[0], accepted_urls=URLS[:1])["investigation_id"]
        self.save(prior, links=[(URLS[0], PHISHING)])
        case_id = self.message(text, check_spam=True, accepted_urls=URLS[:1])["investigation_id"]
        tools = ReviewTools(self.store, case_id)
        histories = [tools.find_related_spam_reports(text), tools.find_related_phishing_reports("example.invalid")]
        self.assertIn(str(similar), [m["case_id"] for m in histories[0]["matches"]])
        self.assertIn(str(prior), [m["case_id"] for m in histories[1]["matches"]])
        with self.assertRaises(KeyError):
            self.store.read_case(case_id)
        self.assertEqual(tools.save_case()["reason_code"], "analysis_not_ready")
        self.assertEqual(tools.record_spam_result(text, SPAM)["reason_code"], "analysis_not_ready")
        self.control("restart")
        with self.store.connect() as conn:
            self.assertEqual(self.store.recorded_results(conn, case_id), {"spam": SPAM})
            self.assertIsNone(conn.execute("SELECT saved_at FROM investigations WHERE id = %s",
                                           (case_id,)).fetchone()["saved_at"])
        self.assertNotIn(str(case_id), [m["case_id"] for m in ReviewTools(self.store).find_related_spam_reports(text)["matches"]])
        self.assertEqual(tools.record_spam_result(text, ERROR)["reason_code"], "result_conflict")
        self.assertEqual(tools.record_phishing_result(0, "wrong", ERROR)["reason_code"], "target_mismatch")
        # Resume using another backend instance and race the last completed check.
        tools = ReviewTools(self.store, case_id)
        barrier = Barrier(2)

        def finish(_):
            barrier.wait(timeout=10)
            return tools.record_phishing_result(0, URLS[0], ERROR)

        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(finish, range(2)))
        self.assertEqual({r["case_id"] for r in receipts}, {str(case_id)})
        self.assertCountEqual([r["already_existed"] for r in receipts], [True, False])
        before = self.store.read_case(case_id)
        tools.find_related_spam_reports("another search")
        self.assertTrue(tools.save_case()["already_existed"])
        self.control("restart")
        self.assertEqual(self.store.read_case(case_id), before)
        app.dependency_overrides[get_store] = lambda: self.store
        self.addCleanup(app.dependency_overrides.pop, get_store)
        with patch.dict("os.environ", DEMO_PASSCODE="test", SESSION_SECRET="test-key"), \
                TestClient(app, base_url="https://team.test") as client:
            client.post("/api/access", json={"passcode": "test"})
            case = client.get(f"/api/cases/{case_id}").json()
            self.assertEqual(case["assessment"], "suspicious")
            self.assertEqual([item["result"] for item in case["related_reports"]], histories)
            self.assertEqual([item["result"] for item in case["tool_results"]], [SPAM, ERROR])

        legit = {"status": "ok", "prediction": {"label": "legitimate"}}
        plain = self.message("Hello class", check_spam=True)["investigation_id"]
        clean = ReviewTools(self.store, plain)
        self.assertIsNone(clean.record_spam_result("Hello class", legit)["case_id"])
        with self.store.connect() as conn:
            self.assertEqual(self.store.recorded_results(conn, plain), {"spam": legit})
        self.assertIsNone(clean.save_case()["case_id"])
        with self.assertRaises(KeyError):
            self.store.read_case(plain)
        requested = ReviewTools(self.store, plain, save_requested=True)
        self.assertEqual(requested.save_case()["case_id"], str(plain))
        self.assertEqual(self.store.read_case(plain)["assessment"], "no_clear_indicators")

        for result, expected in [(PHISHING, "uncertain"), (ERROR, "uncertain"),
                                 ({"status": "inconclusive"}, "uncertain"),
                                 (dict(PHISHING, prediction=dict(PHISHING["prediction"], decision="block")), "suspicious")]:
            link = self.message(URLS[0], accepted_urls=URLS[:1])["investigation_id"]
            self.assertEqual(ReviewTools(self.store, link).record_phishing_result(
                0, URLS[0], result)["case_id"], str(link))
            self.assertEqual(self.store.read_case(link)["assessment"], expected)
        self.assertEqual(ReviewTools(self.store).save_case()["reason_code"], "analysis_not_ready")

    def test_split_preserves_existing_shared_workspace(self):
        from psycopg.types.json import Jsonb
        from apps.api.db import storage
        from apps.api.review_tools import ReviewTools

        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("CREATE DATABASE split_fixture")
        dsn = make_conninfo(self.dsn, dbname="split_fixture")
        run, saved, pending = uuid4(), uuid4(), uuid4()
        match = {"case_id": str(saved), "decision": "warn"}
        related = [{"tool": "find_related_phishing_reports", "result": {"matches": [match]}}]
        legacy = [{"tool": "find_related_phishing_reports", "result": {"matches": [
            {**match, "summary": "Legacy text"}]}}]
        migrations = Path(storage.__file__).parent
        with psycopg.connect(dsn) as conn:
            for name in ("001_investigations.sql", "002_report_tools.sql"):
                conn.execute((migrations / name).read_text())
            conn.execute("INSERT INTO runs (id, current_investigation_id) VALUES (%s,%s)", (run, pending))
            conn.execute("""INSERT INTO messages (run_id, role, text, client_request_id, check_spam, accepted_urls)
                            VALUES (%s,'assistant','Hello','hello',false,'{}')""", (run,))
            source_id, saved_at = conn.execute("""INSERT INTO messages
                (run_id, role, text, client_request_id, investigation_id, check_spam, accepted_urls, summary,
                 assessment, status, saved_at, source_type, related_reports)
                VALUES (%s,'user','Prior message','saved',%s,true,%s,'Original summary','suspicious',
                        'needs_review',clock_timestamp(),'demo',%s) RETURNING id, saved_at""",
                (run, saved, list(URLS[:1]), Jsonb(legacy))).fetchone()
            conn.execute("""INSERT INTO case_spam (investigation_id, source_message_id, result)
                            VALUES (%s,%s,%s)""", (saved, source_id, Jsonb(SPAM)))
            conn.execute("INSERT INTO case_phishing VALUES (%s,0,%s,%s,'example.invalid',%s)",
                         (saved, source_id, URLS[0], Jsonb(ERROR)))
            conn.execute("""INSERT INTO messages (run_id, role, text, client_request_id, investigation_id,
                            check_spam, accepted_urls, review_checks)
                            VALUES (%s,'user','Pending message','pending',%s,true,%s,%s)""",
                         (run, pending, list(URLS[:1]), Jsonb({"spam": SPAM})))

        # Exercise an upgrade from the last deployed schema, including a failed link
        # that finished before the spam model and a previous saved case.
        waiting = uuid4()
        with psycopg.connect(dsn) as conn:
            conn.execute((migrations / "003_split_investigations.sql").read_text())
            msg_id = conn.execute("""INSERT INTO messages (run_id, role, text, client_request_id)
                                     VALUES (%s,'user','Link finished','waiting') RETURNING id""",
                                  (run,)).fetchone()[0]
            conn.execute("""INSERT INTO investigations (id, source_message_id, check_spam, accepted_urls,
                            review_checks) VALUES (%s,%s,true,%s,%s)""",
                         (waiting, msg_id, list(URLS), Jsonb({"1": ERROR})))
        migrate(dsn)
        migrate(dsn)
        store = InvestigationStore(dsn)
        with store.connect() as conn:
            self.assertEqual(store.recorded_results(conn, waiting), {"1": ERROR})
            self.assertEqual(store.recorded_results(conn, pending), {"spam": SPAM})
            columns = conn.execute("""SELECT column_name FROM information_schema.columns
                                      WHERE table_schema = current_schema() AND table_name = 'investigations'""")
            self.assertTrue({"review_checks", "status", "summary"}.isdisjoint(row["column_name"] for row in columns))
            row = conn.execute("SELECT url, hostname FROM case_phishing WHERE investigation_id = %s",
                               (waiting,)).fetchone()
            self.assertEqual(row, {"url": URLS[1], "hostname": "example.invalid"})
        history = store.read_run(run)
        self.assertEqual(history["current_investigation_id"], pending)
        self.assertEqual([m["text"] for m in history["messages"]], ["Hello", "Prior message", "Pending message", "Link finished"])
        self.assertEqual(set(history["messages"][0]), {"id", "run_id", "role", "text", "client_request_id",
                                                      "created_at", "tool_results", "metadata"})
        self.assertEqual([r["case_id"] for r in store.list_cases()], [saved])
        case = store.read_case(saved)
        self.assertEqual((case["source_message_id"], case["saved_at"], case["source_type"], case["spam_text"]),
                         (source_id, saved_at, "demo", "Prior message"))
        self.assertEqual((case["spam_result"], case["links"][0]["result"], case["related_reports"]),
                         (SPAM, ERROR, related))
        self.assertEqual(ReviewTools(store).find_related_spam_reports("Prior message")["matches"][0]["case_id"],
                         str(saved))
        self.assertEqual(ReviewTools(store, pending).record_phishing_result(
            0, URLS[0], PHISHING)["case_id"], str(pending))
        self.assertEqual(store.append_message(run, "user", "Pending message", "pending", check_spam=True,
                                              accepted_urls=URLS[:1])["investigation_id"], pending)

    def test_direct_link_results_and_concurrent_model_completions(self):
        from apps.api.review_tools import ReviewTools

        url = "https://direct-save.invalid/index"
        text = "See " + url
        target = self.message(text, check_spam=True, accepted_urls=[url])
        investigation = target["investigation_id"]
        tools = ReviewTools(self.store, investigation)
        warning = dict(PHISHING, prediction=dict(PHISHING["prediction"], host="direct-save.invalid"))
        self.assertEqual(tools.record_phishing_result(0, url, warning)["reason_code"], "analysis_not_ready")
        self.assertEqual(self.counts(target["id"]), (0, 1))
        self.assertEqual(tools.record_phishing_result(0, url, warning)["reason_code"], "analysis_not_ready")
        self.assertEqual(tools.record_phishing_result(0, url, ERROR)["reason_code"], "result_conflict")
        self.assertEqual(ReviewTools(self.store).find_related_phishing_reports(url)["matches"], [])
        with self.assertRaises(KeyError):
            self.store.read_case(investigation)
        self.assertEqual(tools.record_spam_result(text, SPAM)["case_id"], str(investigation))
        self.assertEqual(self.counts(target["id"]), (1, 1))
        self.assertEqual(ReviewTools(self.store).find_related_phishing_reports(url)["matches"][0]["case_id"],
                         str(investigation))

        target = self.message(text, check_spam=True, accepted_urls=[url])
        tools = ReviewTools(self.store, target["investigation_id"])
        barrier = Barrier(2)
        def complete(kind):
            barrier.wait(timeout=10)
            if kind == "spam":
                return tools.record_spam_result(text, SPAM)
            return tools.record_phishing_result(0, url, ERROR)
        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(complete, ["spam", "link"]))
        self.assertCountEqual([r["status"] for r in receipts], ["ok", "error"])
        self.assertEqual(next(r for r in receipts if r["status"] == "error")["reason_code"], "analysis_not_ready")
        self.assertEqual(self.counts(target["id"]), (1, 1))
        self.assertEqual(self.store.read_case(target["investigation_id"])["assessment"], "suspicious")

    def test_executor_mixed_retry_and_restart(self):
        from apps.api.review_tools import ReviewTools

        urls = ("https://www.mixed.invalid/a", "https://mixed.invalid/b")
        body = "A reward awaits at " + " or ".join(urls)
        decision = RouteDecision("analyze", ("spam", "phishing"), body, urls)
        spam = Mock(return_value=SPAM)
        link = Mock(return_value={"status": "ok", "prediction": {"host": "mixed.invalid", "decision": "open"}})
        args = dict(store=self.store, run_id=self.run, user_text=body, client_request_id="mixed",
                    spam_predictor=spam, phishing_predictor=link)
        # Lose storage access after the first snapshot commits and before the second does.
        with patch.object(ReviewTools, "find_related_phishing_reports", side_effect=psycopg.OperationalError):
            interrupted = execute_route(decision, **args)
        self.assertTrue(interrupted["retryable"])
        investigation = interrupted["investigation_id"]
        with self.store.connect() as conn:
            source = self.store.lock_investigation(conn, investigation)
            self.assertIsNone(source["saved_at"])
            self.assertEqual(len(source["related_reports"]), 1)
            self.assertEqual(set(self.store.recorded_results(conn, investigation)), {"spam", "0", "1"})
        self.assertEqual(ReviewTools(self.store, investigation, defer_save=True).save_case()["reason_code"],
                         "analysis_not_ready")
        self.control("restart")
        barrier = Barrier(2)
        def retry(_):
            barrier.wait(timeout=10)
            return execute_route(decision, **args)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(retry, range(2)))
        self.assertCountEqual([r["already_existed"] for r in responses], [True, False])
        spam.assert_called_once_with(body)
        self.assertEqual(link.call_args_list, [call(url) for url in urls])
        case = self.store.read_case(investigation)
        for response in responses:
            self.assertEqual(response["case_id"], investigation)
            self.assertEqual(response["assessment"], "suspicious")
            self.assertEqual(response["related_reports"], case["related_reports"])
        self.assertEqual([r["tool"] for r in case["related_reports"]],
                         ["find_related_spam_reports", "find_related_phishing_reports"])
        self.assertEqual([r["url"] for r in case["links"]], list(urls))
        self.assertEqual(self.counts(case["source_message_id"]), (1, 2))
        self.assertNotIn("summary", case)

    def test_executor_history_clarify_and_clear(self):
        url = "https://www.www.lookup.invalid/login"
        host = "www.lookup.invalid"
        warn = {"status": "ok", "prediction": {"host": host, "decision": "warn"}}
        decision = RouteDecision("analyze", ("phishing",), urls=(url,))
        args = dict(store=self.store, run_id=self.run, user_text=url)
        first = execute_route(decision, **args, client_request_id="first", phishing_predictor=lambda _: warn)
        pending = Clarification("Which hostname?", "history", ("phishing",), ("other.invalid", host),
                                run_id=self.run)
        resumed = route_request("the second one", RunContext(self.run, pending=pending), predictor=fixture_router)
        history = execute_route(resumed, **args, client_request_id="resumed")
        self.assertEqual(history["related_reports"][0]["result"], {"status": "ok", "hostname": host, "matches": []})
        self.assertEqual(self.store.read_case(first["case_id"])["related_reports"], first["related_reports"])
        clear = execute_route(decision, **args, client_request_id="clear", phishing_predictor=lambda _: {
            "status": "ok", "prediction": {"host": host, "decision": "open"}})
        self.assertEqual((clear["assessment"], clear["case_id"]), ("no_clear_indicators", None))
        matches = clear["related_reports"][0]["result"]["matches"]
        self.assertEqual([(m["case_id"], m["decision"]) for m in matches], [(first["case_id"], "warn")])
        self.assertNotIn("summary", matches[0])
        untouched = Mock(side_effect=AssertionError("classifier called on a non-analysis route"))
        decisions = (RouteDecision("history", ("phishing",), hostnames=(host,)),
                     Clarification("Which host?", "history", ("phishing",)),
                     RouteDecision("out_of_scope", reply="Capabilities"))
        for item in decisions:
            result = execute_route(item, **args, client_request_id="other", spam_predictor=untouched,
                                   phishing_predictor=untouched)
            self.assertEqual(result["tool_results"], [])
            if item.route == "history":
                self.assertEqual(result["related_reports"][0]["result"]["matches"], matches)
            else:
                self.assertTrue(result["reply"])
                self.assertEqual(result["related_reports"], [])
        untouched.assert_not_called()
        with self.store.connect() as conn:
            self.assertEqual(conn.execute("""SELECT count(*) AS n FROM investigations i JOIN messages m
                ON i.source_message_id=m.id WHERE m.run_id=%s""", (self.run,)).fetchone()["n"], 2)
            source = self.store.lock_investigation(conn, clear["investigation_id"])
            self.assertEqual(source["related_reports"], clear["related_reports"])
            self.assertIsNone(source["saved_at"])

    def test_executor_lookup_failure_snapshot_and_classifier_error(self):
        body = "Lookup failure fixture"
        url = "https://failure.invalid/path"
        decision = RouteDecision("analyze", ("spam", "phishing"), body, (url,))
        with patch("apps.api.review_tools._rank_spam_candidates", side_effect=psycopg.OperationalError):
            result = execute_route(decision, store=self.store, run_id=self.run, user_text=body + " " + url,
                                   client_request_id="lookup-failed", spam_predictor=lambda _: ERROR,
                                   phishing_predictor=lambda _: {"status": "ok", "prediction": {
                                       "host": "failure.invalid", "decision": "open"}})
        case = self.store.read_case(result["case_id"])
        self.assertEqual(case["assessment"], "uncertain")
        self.assertEqual(case["spam_result"], ERROR)
        self.assertEqual(case["links"][0]["result"]["prediction"]["decision"], "open")
        failed, empty = [report["result"] for report in case["related_reports"]]
        self.assertEqual(failed["reason_code"], "lookup_failed")
        self.assertEqual(empty["matches"], [])

    def test_offline_chat_concurrent_replay_and_failed_answer(self):
        import time
        from functools import partial
        from apps.api.chat import ChatUnavailable, run_chat

        predictor = Mock(side_effect=fixture_router)
        classifier = Mock(return_value=SPAM)
        executor = Mock(wraps=partial(execute_route, spam_predictor=classifier))
        broken = Mock(side_effect=RuntimeError("answer unavailable"))
        body = "  special offline retry body  "
        original = f'Is this spam? “{body}”'
        args = dict(store=self.store, run_id=None, message=original, request_id=str(uuid4()),
                    deadline=time.monotonic()+90, admit=lambda: None, predictor=predictor, execute=executor)
        with self.assertRaises(ChatUnavailable):
            run_chat(**args, answer=broken)
        with self.store.connect() as conn:
            row = conn.execute("""SELECT i.saved_at, i.spam_text, m.text FROM investigations i JOIN messages m
                                  ON i.source_message_id=m.id WHERE m.client_request_id=%s""",
                               (args["request_id"],)).fetchone()
            self.assertIsNotNone(row["saved_at"])
            self.assertEqual((row["spam_text"], row["text"]), (body, original))
        recovered = Mock(wraps=fixture_answer)
        barrier = Barrier(2)
        def retry(_):
            barrier.wait(timeout=10)
            return run_chat(**args, answer=recovered)
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.map(retry, range(2))
        self.assertEqual(a, b)
        self.assertEqual(len(self.store.read_run(a["run_id"])["messages"]), 2)
        predictor.assert_called_once()
        executor.assert_called_once()
        classifier.assert_called_once_with(body)
        recovered.assert_called_once()
        with self.assertRaisesRegex(ValueError, "request_conflict"):
            run_chat(**dict(args, message=original.strip("”")), answer=fixture_answer)

    def test_offline_spam_relevance_and_lookup_errors(self):
        from apps.api.chat_answers import answer_turn
        from apps.api.chat import run_chat
        import time
        query = "Please share your account verification code with the person who called about your support ticket."
        typo = query.replace("verification", "verificaton")
        reverse = query.replace("Please share", "Please never share")

        def lookup():
            return run_chat(self.store, self.run, f'Have we seen a message like “{query}” before?',
                            str(uuid4()), deadline=time.monotonic()+90, admit=lambda: None, predictor=fixture_router, answer=fixture_answer)

        # Seed prior reports in a different run so the current investigation exclusion is exercised normally.
        prior = self.store.create_run()
        def seed(body):
            row = self.store.append_message(prior, "user", body, str(uuid4()), check_spam=True)
            return str(self.save(row["investigation_id"], SPAM)["case_id"])
        reverse_id = seed(reverse)
        first = lookup()
        self.assertIn("no clearly related", first["reply"])
        self.assertNotIn(reverse_id, first["reply"])
        typo_id = seed(typo)
        second = lookup()
        matches = second["related_reports"][0]["result"]["matches"]
        self.assertEqual({m["case_id"] for m in matches}, {typo_id, reverse_id})
        self.assertIn(typo_id, second["reply"])
        self.assertNotIn(reverse_id, second["reply"])
        self.assertIn("1 related saved report", second["reply"])
        invented = lambda **kwargs: [{"case_id": "invented", "reason": "Made up."}]
        self.assertIn("no clearly related", answer_turn(second, select=invented))
        with patch("apps.api.review_tools._rank_spam_candidates", side_effect=psycopg.OperationalError):
            self.assertIn("lookup unavailable", lookup()["reply"])
        with patch("src.predict.predict_scam", side_effect=FileNotFoundError):
            unavailable = run_chat(self.store, self.run, 'Is this spam? “Hello class”', str(uuid4()),
                                   deadline=time.monotonic()+90, admit=lambda: None, predictor=fixture_router, answer=fixture_answer)
        self.assertIn("Message scoring is unavailable", unavailable["reply"])
        self.assertIn("Earlier reports", unavailable["reply"])

    @patch("apps.api.main.chat_dependencies", fixture_dependencies)
    def test_chat_restores_clarification_and_real_phishing_results(self):
        from fastapi.testclient import TestClient
        from apps.api.main import app, get_store

        app.dependency_overrides[get_store] = lambda: self.store
        self.addCleanup(app.dependency_overrides.pop, get_store)
        with patch.dict("os.environ", DEMO_PASSCODE="test", SESSION_SECRET="test-key"), \
                TestClient(app, base_url="https://team.test") as client:
            client.post("/api/access", json={"passcode": "test"}).raise_for_status()

            def send(message):
                payload = {"run_id": str(self.run), "client_request_id": str(uuid4()), "message": message}
                response = client.post("/api/chat", json=payload)
                response.raise_for_status()
                return response.json()

            first = send("https://example.com https://example.org")
            self.assertEqual(first["route"], "analyze")
            for check in first["tool_results"]:
                prediction = check["result"]["prediction"]
                self.assertEqual(prediction["decision"], "open")
                self.assertIn(f"Based on its hostname, {prediction['host']} looks safe to open.", first["reply"])
                self.assertNotIn(f"{prediction['score']:.4f}", first["reply"])
            question = send("Have we seen that host before?")
            self.assertEqual(question["route"], "clarify")
            self.assertEqual(question["tool_results"], [])
            restored = client.get(f"/api/runs/{self.run}").json()["messages"]
            self.assertEqual(restored[-1]["content"], question["reply"])
            self.assertLess(question["reply"].index("example.com"), question["reply"].index("example.org"))
            result = send("the second one")
            self.assertEqual(result["route"], "history")
            self.assertEqual(result["tool_results"], [])
            self.assertEqual([r["arguments"]["hostname"] for r in result["related_reports"]], ["example.org"])
            restored = client.get(f"/api/runs/{self.run}").json()["messages"]
            self.assertEqual(len(restored), 6)
            self.assertEqual(restored[-1]["related_reports"], result["related_reports"])
            with self.store.connect() as conn:
                count = conn.execute("""SELECT count(*) AS n FROM investigations i JOIN messages m
                    ON m.id=i.source_message_id WHERE m.run_id=%s""", (self.run,)).fetchone()["n"]
                self.assertEqual(count, 1)

    def test_live_api_recovers_after_answer_timeout(self):
        import httpx
        from fastapi.testclient import TestClient
        from apps.api.main import app, get_store
        from tests.fixtures.openai_response import response

        self.enterContext(patch("src.predict.predict_scam", side_effect=FileNotFoundError))
        body = "Unique saved finding for the provider retry test"
        prior = self.store.append_message(self.store.create_run(), "user", body, "seed", check_spam=True)
        case_id = str(self.save(prior["investigation_id"], SPAM)["case_id"])
        app.dependency_overrides[get_store] = lambda: self.store
        self.addCleanup(app.dependency_overrides.pop, get_store)
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("apps.api.live_chat.LEDGER", Path(directory) / "usage"))
        post = self.enterContext(patch("apps.api.live_chat.httpx.post"))
        self.enterContext(patch.dict("os.environ", OPENAI_API_KEY="",
                                     DEMO_PASSCODE="pass", SESSION_SECRET="test-secret"))
        client = self.enterContext(TestClient(app, base_url="https://team.test"))
        self.assertEqual(client.post("/api/access", json={"passcode": "pass"}).json()["chat_mode"], "live")
        payload = {"client_request_id": str(uuid4()), "message": f'Is this spam? “{body}”'}
        missing = client.post("/api/chat", json=payload)
        self.assertEqual(missing.status_code, 503)
        self.assertIn("OPENAI_API_KEY", missing.json()["detail"])
        post.assert_not_called()
        self.enterContext(patch.dict("os.environ", OPENAI_API_KEY="fixture-only"))
        post.side_effect = [
            response({"proposal": {"route": "analyze", "checks": ["spam"], "message_text": body}}),
            httpx.ReadTimeout("test"), response("broken JSON"),
            response({"selections": [{"case_id": case_id, "reason": "Both contain the same message."}]}),
        ]
        self.assertEqual(client.post("/api/chat", json=payload).status_code, 504)
        self.assertEqual(client.post("/api/chat", json=payload).status_code, 503)
        with self.store.connect() as conn:
            snapshot = conn.execute("""SELECT i.id, i.saved_at FROM investigations i JOIN messages m
                ON i.source_message_id=m.id WHERE m.client_request_id=%s""", (payload["client_request_id"],)).fetchone()
        self.assertIsNotNone(snapshot["saved_at"])
        with patch("apps.api.live_chat.LiveAgent.route", side_effect=AssertionError("rerouted")):
            final = client.post("/api/chat", json=payload).json()
            self.assertEqual(final["case_id"], str(snapshot["id"]))
            self.assertIn("Message scoring is unavailable.", final["reply"])
            self.assertIn(case_id, final["reply"])
            self.assertEqual(client.post("/api/chat", json=payload).json(), final)
        self.assertEqual(post.call_count, 4)
        self.assertEqual(len(client.get("/api/runs/" + final["run_id"]).json()["messages"]), 2)

    @patch("apps.api.main.chat_dependencies", fixture_dependencies)
    def test_chat_limits_and_deadline(self):
        import time
        from fastapi.testclient import TestClient
        from apps.api.main import app, get_store
        from apps.api.chat import ChatUnavailable, run_chat

        def too_many(*args, before_tool, **kwargs):
            for _ in range(9):
                before_tool()
            self.fail("ninth call was allowed")

        with self.assertRaisesRegex(ChatUnavailable, "tool limit"):
            run_chat(self.store, self.run, "Hello", "tool-budget", deadline=time.monotonic()+90,
                     admit=lambda: None, execute=too_many, predictor=fixture_router, answer=fixture_answer)
        app.dependency_overrides[get_store] = lambda: self.store
        self.addCleanup(app.dependency_overrides.pop, get_store)
        with patch.dict("os.environ", DEMO_PASSCODE="test", SESSION_SECRET="test-key"), TestClient(app, base_url="https://team.test") as client:
            client.post("/api/access", json={"passcode": "test"})
            first = dict(message="Hi", client_request_id=str(uuid4()), run_id=str(self.run))
            for i in range(10):
                response = client.post("/api/chat", json=first if i == 0 else dict(first, client_request_id=str(uuid4())))
                self.assertEqual(response.status_code, 200)
            self.assertEqual(client.post("/api/chat", json=first).status_code, 200)
            limited = client.post("/api/chat", json=dict(first, client_request_id=str(uuid4())))
            self.assertEqual(limited.status_code, 429)
            self.assertGreater(int(limited.headers["Retry-After"]), 0)
            with patch("apps.api.main.CHAT_TIMEOUT", 0):
                self.assertEqual(client.post("/api/chat", json=first).status_code, 504)
