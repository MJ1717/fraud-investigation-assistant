"""Password-protected Team 5 shared investigation workspace."""
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from apps.api.access import require_login, router as access_router
from apps.api.db.setup import database_dsn
from apps.api.db.storage import InvestigationStore

load_dotenv(Path(__file__).resolve().parents[2] / ".env")
app = FastAPI(title="Team 5 shared workspace")
app.include_router(access_router)
workspace = APIRouter(prefix="/api", dependencies=[Depends(require_login)])
SETUP_REPLY = "Hello! FastAPI received your message."


@app.middleware("http")
async def protect_browser_requests(request: Request, call_next):
    origin = request.headers.get("origin")
    if (request.method in {"POST", "DELETE"} and origin
            and origin != f"{request.url.scheme}://{request.url.netloc}"):
        return JSONResponse({"detail": "Cross-origin request rejected."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(psycopg.Error)
async def database_error(request, exc):
    return JSONResponse({"detail": "Database unavailable. Check the local PostgreSQL service."},
                        status_code=503)


def get_store():
    return InvestigationStore(database_dsn())


Store = Annotated[InvestigationStore, Depends(get_store)]


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
    client_request_id: str = Field(min_length=1, max_length=128)
    run_id: UUID | None = None


@workspace.post("/chat")
def chat(request: ChatRequest, store: Store):
    try:
        run_id = store.record_chat(request.run_id, request.message, request.client_request_id, SETUP_REPLY)
    except KeyError:
        raise HTTPException(404, "Run not found.") from None
    except ValueError:
        raise HTTPException(409, "Request ID was used for a different message.") from None
    return {"run_id": run_id, "reply": SETUP_REPLY, "tool_results": [],
            "assessment": "not_applicable", "case_id": None}


@workspace.get("/runs")
def list_runs(store: Store):
    return {"runs": store.list_runs()}


@workspace.get("/runs/{run_id}")
def get_run(run_id: UUID, store: Store):
    try:
        run = store.read_run(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found.") from None
    return {"run_id": run_id, "messages": [
        {"role": row["role"], "content": row["text"], "tool_results": row["tool_results"]}
        for row in run["messages"]
    ]}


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
        **case, "created_at": case["saved_at"],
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
