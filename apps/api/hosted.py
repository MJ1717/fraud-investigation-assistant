"""Serve the built React client and API from one HTTPS origin on Render."""
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from apps.api.main import app


dist = Path(__file__).resolve().parents[1] / "web" / "dist"
app.mount("/", StaticFiles(directory=dist, html=True), name="web")
