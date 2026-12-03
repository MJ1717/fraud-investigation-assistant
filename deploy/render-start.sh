#!/usr/bin/env bash
set -euo pipefail
export HF_HOME="${HF_HOME:-$PWD/.cache/huggingface}"
: "${DATABASE_URL:?}" "${DEMO_PASSCODE:?}" "${SESSION_SECRET:?}" "${OPENAI_API_KEY:?}"

python -m apps.api.db.setup
python -m apps.api.db.seed_demo
exec python -m uvicorn apps.api.hosted:app --host 0.0.0.0 --port "${PORT:?}" --proxy-headers --forwarded-allow-ips='*'
