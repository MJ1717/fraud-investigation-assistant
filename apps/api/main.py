"""Local chat setup and PostgreSQL connectivity check."""

import os
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, StringConstraints

load_dotenv(Path(__file__).resolve().parents[2] / ".env")
app = FastAPI(title="Team 5 local chat")


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
    client_request_id: str = Field(min_length=1, max_length=128)
    conversation_id: UUID | None = None


@app.post("/api/chat")
def chat(request: ChatRequest):
    return {
        "conversation_id": request.conversation_id or uuid4(),
        "reply": "Hello! FastAPI received your message.",
        "tool_results": [],
        "assessment": "not_applicable",
        "case_id": None,
    }


@app.get("/api/health/db")
def database_health():
    try:
        with psycopg.connect(
            host="127.0.0.1",
            port=55432,
            dbname=os.environ["POSTGRES_DB"],
            user=os.environ["POSTGRES_USER"],
            password=os.environ["POSTGRES_PASSWORD"],
            connect_timeout=3,
        ) as connection:
            result = connection.execute("SELECT 1").fetchone()
    except (KeyError, psycopg.Error):
        raise HTTPException(503, "Check the database settings in .env and run docker compose up -d db.") from None
    if result != (1,):
        raise HTTPException(503, "The database check did not return the expected result.")
    return {"status": "connected"}
