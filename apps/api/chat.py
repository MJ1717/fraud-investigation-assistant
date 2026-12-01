"""Coordinate a shared chat turn, checkpointing the route and findings across retries."""

from dataclasses import asdict
import time
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

from apps.api.chat_mode import LiveChatError
from apps.api.chat_answers import answer_turn, fixture_router
from apps.api.request_router import Clarification, Evidence, RouteDecision, RunContext, route_request
from apps.api.route_executor import execute_route


class ChatUnavailable(Exception):
    pass


def _decision(data):
    values = dict(data)
    if values["route"] == "clarify":
        del values["route"]
        values["run_id"] = UUID(values["run_id"])
        for key in ("pending_checks", "choices", "known_targets"):
            values[key] = tuple(values[key])
        return Clarification(**values)
    for key in ("checks", "urls", "hostnames"):
        values[key] = tuple(values[key])
    return RouteDecision(**values)


def _context(conn, run_id, turn_id):
    # Only earlier turns can supply context, even when resuming after another browser sent a turn.
    last = conn.execute("""SELECT a.metadata FROM messages a JOIN messages u USING (run_id, client_request_id)
        WHERE a.run_id=%s AND a.role='assistant' AND u.role='user' AND u.id < %s
        ORDER BY u.id DESC LIMIT 1""", (run_id, turn_id)).fetchone()
    pending = last["metadata"].get("clarification") if last else None
    prior = conn.execute("""SELECT u.metadata->'decision' AS decision, i.spam_text, i.accepted_urls
        FROM messages u LEFT JOIN investigations i ON i.source_message_id=u.id
        WHERE u.run_id=%s AND u.role='user' AND u.id < %s
          AND (i.id IS NOT NULL OR u.metadata->'decision'->>'route' IN ('analyze','history'))
        ORDER BY u.id DESC LIMIT 1""", (run_id, turn_id)).fetchone()
    evidence = None
    if prior:
        data = prior["decision"]
        evidence = (Evidence(run_id, data["message_text"], tuple(data["urls"]), tuple(data["hostnames"]))
                    if data else Evidence(run_id, prior["spam_text"], tuple(prior["accepted_urls"])))
    return RunContext(run_id, evidence, _decision(pending) if pending else None)


def _checkpoint(conn, message_id, **metadata):
    conn.execute("UPDATE messages SET metadata=metadata || %s WHERE id=%s",
                 (Jsonb(jsonable_encoder(metadata)), message_id))


def public_message(row):
    public = {"role": row["role"], "content": row["text"], "client_request_id": row["client_request_id"], "tool_results": row["tool_results"]}
    if row["role"] == "assistant":
        public.update(row["metadata"].get("response", {}))
    return public


def run_chat(store, run_id, message, request_id, *, deadline, admit, predictor=fixture_router,
             execute=execute_route, answer=answer_turn, on_status=lambda stage: None):
    tool_count = 0

    def check_time():
        if time.monotonic() >= deadline:
            raise TimeoutError("Chat deadline exceeded.")

    def before_tool(stage=None):
        nonlocal tool_count
        check_time()
        tool_count += 1
        if tool_count > 8:
            raise ChatUnavailable("Chat tool limit reached.")
        if stage:
            on_status(stage)

    check_time()
    with store.connect() as conn:
        conn.autocommit = True
        # Serialize changes to conversational context. Keep slow model calls outside transactions.
        remaining_ms = max(1, int(1000 * (deadline - time.monotonic())))
        conn.execute("SELECT set_config('lock_timeout', %s, false)", (f"{remaining_ms}ms",))
        admitted = False
        if run_id is None:
            conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", ("opening:" + request_id,))
            existing = conn.execute("SELECT id FROM runs WHERE opening_request_id=%s", (request_id,)).fetchone()
            if existing:
                run_id = existing["id"]
            else:
                check_time()
                admit()
                admitted = True
                run_id = store.open_chat_run(request_id)
        conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", ("chat:" + str(run_id),))
        check_time()
        rows = conn.execute("""SELECT * FROM messages WHERE run_id=%s AND client_request_id=%s""",
                            (run_id, request_id)).fetchall()
        previous = {r["role"]: r for r in rows}
        user = previous.get("user")
        if user and user["text"] != message:
            raise ValueError("request_conflict")
        if saved := previous.get("assistant"):
            return {"run_id": run_id, "reply": saved["text"], "tool_results": saved["tool_results"],
                    "assessment": "not_applicable", "case_id": None, **saved["metadata"].get("response", {})}
        if not admitted:
            admit()
        if user is None:
            with conn.transaction():
                user = store._append(conn, run_id, "user", message, request_id)
        metadata = user["metadata"]
        if "decision" in metadata:
            decision = _decision(metadata["decision"])
        else:
            decision = route_request(message, _context(conn, run_id, user["id"]), predictor=predictor)
            check_time()
            with conn.transaction():
                if decision.route == "analyze":
                    store.attach_investigation(conn, run_id, user["id"], decision.message_text, decision.urls)
                _checkpoint(conn, user["id"], decision=asdict(decision))

        outcome = metadata.get("outcome")
        if outcome is None:
            outcome = execute(decision, store=store, run_id=run_id, user_text=message,
                              client_request_id=request_id, before_tool=before_tool)
            if outcome["status"] != "ok":
                raise ChatUnavailable("Unable to complete this turn. Please retry.")
            _checkpoint(conn, user["id"], outcome=outcome)
        check_time()
        try:
            on_status("preparing")
            reply = answer(outcome)
        except (LiveChatError, TimeoutError):
            raise
        except Exception as exc:
            raise ChatUnavailable("Could not prepare the reply. Please retry.") from exc
        check_time()
        fields = {k: outcome[k] for k in ("route", "assessment", "case_id", "related_reports")}
        results = outcome["tool_results"]
        with conn.transaction():
            assistant = store._append(conn, run_id, "assistant", reply, request_id, tool_results=results)
            _checkpoint(conn, assistant["id"], response=fields, clarification=outcome.get("clarification"))
            # The full intermediate outcome is needed only until the answer is durable.
            conn.execute("UPDATE messages SET metadata=metadata - 'outcome' WHERE id=%s", (user["id"],))
        return {"run_id": run_id, "reply": reply, "tool_results": results, **fields}
