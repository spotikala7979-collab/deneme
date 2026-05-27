from __future__ import annotations

import logging
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from .config import settings
from .database import AlertDatabase
from .tracker import VwapTracker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")

BASE_DIR = Path(__file__).resolve().parent
app = FastAPI(title=settings.app_name)
security = HTTPBasic(auto_error=False)
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

db = AlertDatabase(settings.db_path)
tracker = VwapTracker(db=db, cfg=settings)


def panel_auth(credentials: HTTPBasicCredentials | None = Depends(security)) -> bool:
    """Optional HTTP Basic auth. Set PANEL_PASSWORD on Railway to enable it."""
    if not settings.panel_password:
        return True
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Basic"},
        )
    user_ok = secrets.compare_digest(credentials.username, settings.panel_user)
    pass_ok = secrets.compare_digest(credentials.password, settings.panel_password)
    if not (user_ok and pass_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Basic"},
        )
    return True


@app.on_event("startup")
async def startup_event() -> None:
    await tracker.start()


@app.on_event("shutdown")
async def shutdown_event() -> None:
    await tracker.stop()


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, _: bool = Depends(panel_auth)) -> HTMLResponse:
    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "app_name": settings.app_name,
            "reset_time": f"{settings.reset_hour:02d}:{settings.reset_minute:02d}",
            "alert_after_minutes": settings.alert_after_minutes,
        },
    )


@app.get("/api/state")
async def api_state(_: bool = Depends(panel_auth)) -> dict:
    return await tracker.snapshot()


@app.get("/health")
async def health() -> dict:
    snap = await tracker.snapshot()
    return {
        "ok": bool(snap["running"]),
        "symbols": snap["symbol_count"],
        "symbols_with_price": snap["symbols_with_price"],
        "last_message_at": snap["last_message_at"],
    }
