"""Password gate for the single-worker demo. All signed-in browsers share storage."""
from collections import deque
import hashlib
import hmac
import math
import os
import secrets
from threading import Lock
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from apps.api.chat_mode import chat_mode

router = APIRouter()
COOKIE = "workspace_access"
LIFETIME = 7 * 24 * 60 * 60
_failures: dict[str, deque[float]] = {}
_lock = Lock()


class Login(BaseModel):
    passcode: str = Field(max_length=1024)


def secret(name):
    value = os.getenv(name)
    if not value:
        raise HTTPException(503, "Configure the workspace login on the server.")
    return value.encode()


def signature(payload):
    return hmac.new(secret("SESSION_SECRET"), payload.encode(), hashlib.sha256).hexdigest()


def require_login(request: Request):
    token = request.cookies.get(COOKIE, "")
    try:
        payload, digest = token.rsplit(".", 1)
        expiry, _ = payload.split(".", 1)
        if (token.isascii() and int(expiry) > time.time()
                and secrets.compare_digest(signature(payload), digest)):
            return
    except ValueError:
        pass
    raise HTTPException(401, "Sign in to the shared workspace.")


@router.get("/api/access")
def status(request: Request):
    require_login(request)
    return {"authenticated": True, "chat_mode": chat_mode()}


@router.post("/api/access")
def login(body: Login, request: Request, response: Response):
    password = secret("DEMO_PASSCODE")
    ip = request.client.host if request.client else "local"
    now = time.monotonic()
    with _lock:
        for key in list(_failures):
            attempts = _failures[key]
            while attempts and attempts[0] <= now - 60:
                attempts.popleft()
            if not attempts:
                del _failures[key]
        attempts = _failures.get(ip)
        if attempts and len(attempts) >= 5:
            seconds = max(1, math.ceil(attempts[0] + 60 - now))
            raise HTTPException(429, "Too many attempts.", headers={"Retry-After": str(seconds)})
        if not secrets.compare_digest(body.passcode.encode(), password):
            _failures.setdefault(ip, deque()).append(now)
            raise HTTPException(401, "Incorrect password.")
    payload = f"{int(time.time()) + LIFETIME}.{secrets.token_urlsafe(24)}"
    local_http = request.url.scheme == "http" and request.url.hostname in ("localhost", "127.0.0.1", "::1")
    response.set_cookie(COOKIE, f"{payload}.{signature(payload)}", max_age=LIFETIME,
                        httponly=True, samesite="lax", secure=not local_http)
    return {"authenticated": True, "chat_mode": chat_mode()}


@router.delete("/api/access")
def logout(response: Response):
    response.delete_cookie(COOKIE, httponly=True, samesite="lax")
    return {"authenticated": False}


_chat_times: dict[str, deque[float]] = {}


def admit_chat(token: str):
    """Single-worker rolling window keyed by the authenticated browser's cookie digest."""
    session = hashlib.sha256(token.encode()).hexdigest()
    now = time.monotonic()
    with _lock:
        for key, times in list(_chat_times.items()):
            while times and times[0] <= now - 60:
                times.popleft()
            if not times:
                del _chat_times[key]
        times = _chat_times.setdefault(session, deque())
        if len(times) >= 10:
            raise HTTPException(429, "Chat rate limit reached.",
                                headers={"Retry-After": str(max(1, math.ceil(60 - now + times[0])))})
        times.append(now)
