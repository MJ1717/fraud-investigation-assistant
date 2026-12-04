#!/usr/bin/env bash
set -euo pipefail
export HF_HOME="${HF_HOME:-$PWD/.cache/huggingface}"

npm --prefix apps/web ci --include=dev
npm --prefix apps/web run build
python -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch>=2.7,<3'
python -m pip install -r apps/api/requirements.txt

# Exercise request middleware and static serving before promoting this build.
python - <<'PY'
import asyncio

import httpx

from apps.api.hosted import app


async def check():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://testserver") as client:
        page = await client.get("/")
        page.raise_for_status()
        if '<div id="root">' not in page.text:
            raise RuntimeError("Hosted homepage is missing the React root")
        access = await client.get("/api/access")
        if access.status_code != 401:
            raise RuntimeError(f"Expected sign-in gate, received HTTP {access.status_code}")


asyncio.run(check())
PY
python -c 'from src.scam import load_scam_model; load_scam_model()'
