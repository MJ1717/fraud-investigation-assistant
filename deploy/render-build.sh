#!/usr/bin/env bash
set -euo pipefail
export HF_HOME="${HF_HOME:-$PWD/.cache/huggingface}"

npm --prefix apps/web ci --include=dev
npm --prefix apps/web run build
python -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch>=2.7,<3'
python -m pip install -r apps/api/requirements.txt
python -c 'from src.scam import load_scam_model; load_scam_model()'
