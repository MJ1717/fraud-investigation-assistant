"""Password-protected Team 5 shared investigation workspace."""
import asyncio
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, StringConstraints, field_validator

from apps.api.chat_mode import LiveChatError
from apps.api.live_chat import chat_dependencies
from apps.api.chat import ChatUnavailable, public_message, run_chat
from apps.api.request_router import RoutingError
from apps.api.access import COOKIE, admit_chat, require_login, router as access_router
from apps.api.db.setup import database_dsn
from apps.api.db.storage import InvestigationStore

load_dotenv(Path(__file__).resolve().parents[2] / ".env")
app = FastAPI(title="Team 5 shared workspace")
app.include_router(access_router)
workspace = APIRouter(prefix="/api", dependencies=[Depends(require_login)])
CHAT_TIMEOUT = 90


@app.middleware("http")
async def protect_browser_requests(request: Request, call_next):
    origin = request.headers.get("origin")
    if (request.method in {"POST", "DELETE"} and origin
            and origin != f"{request.url.scheme}://{request.url.netloc}"):
        return JSONResponse({"detail": "Cross-origin request rejected."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(LiveChatError)
async def live_chat_error(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.exception_handler(psycopg.Error)
async def database_error(request, exc):
    return JSONResponse({"detail": "Database unavailable. Check the local PostgreSQL service."},
                        status_code=503)


def get_store():
    return InvestigationStore(database_dsn())


Store = Annotated[InvestigationStore, Depends(get_store)]


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(min_length=1, max_length=10000)]
    client_request_id: str = Field(min_length=1, max_length=128)
    run_id: UUID | None = None

    @field_validator("message")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Please enter a message.")
        return value


async def complete_chat(request, token, store, on_status):
    deadline = time.monotonic() + CHAT_TIMEOUT
    try:
        return await asyncio.wait_for(asyncio.to_thread(
            run_chat, store, request.run_id, request.message, request.client_request_id,
            deadline=deadline, admit=lambda: admit_chat(token), on_status=on_status, **chat_dependencies(deadline),
        ), timeout=CHAT_TIMEOUT)
    except (TimeoutError, psycopg.errors.LockNotAvailable):
        raise HTTPException(504, "Chat timed out. Retry this turn.") from None
    except KeyError as exc:
        if exc.args != ("run_not_found",):
            raise
        raise HTTPException(404, "Run not found.") from None
    except ValueError as exc:
        if exc.args != ("request_conflict",):
            raise
        raise HTTPException(409, "Request ID was used for a different message.") from None
    except (RoutingError, ChatUnavailable):
        raise HTTPException(503, "Could not complete the chat reply. Please retry.") from None


@workspace.post("/chat")
async def chat(request: ChatRequest, browser: Request, store: Store):
    token = browser.cookies[COOKIE]
    if "application/x-ndjson" not in browser.headers.get("accept", ""):
        return await complete_chat(request, token, store, lambda stage: None)

    async def events():
        queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def progress(stage):
            loop.call_soon_threadsafe(queue.put_nowait, {"type": "status", "stage": stage})

        async def produce():
            try:
                result = await complete_chat(request, token, store, progress)
                event = {"type": "result", "result": jsonable_encoder(result)}
            except HTTPException as exc:
                event = {"type": "error", "status": exc.status_code, "detail": exc.detail,
                         "retry_after": (exc.headers or {}).get("Retry-After")}
            except LiveChatError as exc:
                event = {"type": "error", "status": 503, "detail": str(exc)}
            except psycopg.Error:
                event = {"type": "error", "status": 503, "detail": "Database unavailable. Please retry."}
            except Exception:
                logging.getLogger(__name__).exception("Could not finish chat stream")
                event = {"type": "error", "status": 500, "detail": "Could not finish this turn. Please retry."}
            await queue.put(event)

        worker = asyncio.create_task(produce())
        try:
            while True:
                event = await queue.get()
                yield json.dumps(event) + "\n"
                if event["type"] != "status":
                    break
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    return StreamingResponse(events(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"})


@workspace.get("/runs")
def list_runs(store: Store):
    return {"runs": store.list_runs()}


@workspace.get("/runs/{run_id}")
def get_run(run_id: UUID, store: Store):
    try:
        run = store.read_run(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found.") from None
    return {"run_id": run_id, "messages": [public_message(row) for row in run["messages"]]}


class CaseSummary(BaseModel):
    case_id: UUID
    preview: str
    assessment: str
    source_type: Literal["user", "demo"]
    created_at: datetime


class CaseList(BaseModel):
    cases: list[CaseSummary]


class CaseInput(BaseModel):
    text: str | None
    urls: list[str]


class SavedCheck(BaseModel):
    tool: Literal["analyze_message", "analyze_url"]
    result: dict


class CaseDetail(CaseSummary):
    run_id: UUID
    original_text: str
    input: CaseInput
    tool_results: list[SavedCheck]
    related_reports: list[dict]


@workspace.get("/cases", response_model=CaseList)
def list_cases(store: Store):
    return {"cases": store.list_cases()}


@workspace.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(case_id: UUID, store: Store):
    try:
        case = store.read_case(case_id)
    except KeyError:
        raise HTTPException(404, "Case not found.") from None
    spam_result = case["spam_result"]
    checks = []
    if spam_result is not None:
        checks.append({"tool": "analyze_message", "result": spam_result})
    checks.extend({"tool": "analyze_url", "result": link["result"]} for link in case["links"])
    return {
        **case, "created_at": case["saved_at"], "original_text": case["text"],
        "input": {"text": case["spam_text"],
                  "urls": [link["url"] for link in case["links"]]},
        "tool_results": checks,
    }


@workspace.get("/health/db")
def database_health(store: Store):
    with psycopg.connect(store.dsn) as conn:
        conn.execute("SELECT 1")
    return {"status": "connected"}


app.include_router(workspace)
