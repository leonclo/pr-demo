import logging
import re
import secrets
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from app.admin import inside as inside_router
from app.admin import router as admin_router
from app.admin_edit import router as admin_edit_router  # also adds the prompt texts to the inside router
from app.api import router
from app.auth import router as auth_router
from app.config import ROOT, get_settings
from app.db import engine
from app.demo.api import router as demo_router
from app.firm import FIRM

log = logging.getLogger(__name__)

# Embedding models: "idle" (warm-up never started: tests, scripts) | "loading" | "ready" | "failed". Health reports
# 503 while loading, so a deploy only goes live (the host's health check) once drafting won't wait on a cold model.
MODELS = {"state": "idle"}


def _warm_up() -> None:
    from app.search.embeddings import warm_up

    try:
        warm_up()
        MODELS["state"] = "ready"
        log.info("embedding models loaded")
    except Exception:
        MODELS["state"] = "failed"  # don't block the deploy: search and drafting retry on first use
        log.exception("embedding warm-up failed; search and drafting will retry on first use")
    if get_settings().demo_mode:  # first start: draft the sample briefs (Claude), with the models already loaded
        from app.db import SessionLocal
        from app.demo.samples import draft_if_missing

        try:
            with SessionLocal() as s:
                for line in draft_if_missing(s):
                    log.info("demo %s", line)
        except Exception:
            log.exception("drafting the demo samples failed; run python -m app.cli demo-samples")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.check_production()
    if not settings.auth_enabled and not settings.demo_mode:
        log.warning("sign-in is OFF (GOOGLE_OAUTH_CLIENT_ID unset): fine for local dev only")
    MODELS["state"] = "loading"
    threading.Thread(target=_warm_up, daemon=True).start()
    if settings.demo_mode:
        from app.demo.visitors import start_cleanup

        start_cleanup()  # visitor drafts expire after DEMO_RETENTION_HOURS
    yield


settings = get_settings()
_firm = re.sub(r"[^a-z0-9]+", "_", FIRM.name.lower()).strip("_")
# the public demo publishes no API docs (/docs, /openapi.json): visitors see only the app
_docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.demo_mode else {}
app = FastAPI(title=f"{FIRM.name} proposal assistant", lifespan=lifespan, **_docs)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret or secrets.token_urlsafe(32),  # dev: sessions reset on restart
    session_cookie=f"{_firm}_session",
    max_age=14 * 24 * 3600,
    same_site="lax",
    https_only=bool(settings.public_base_url and settings.public_base_url.startswith("https")),
)
app.include_router(auth_router)
app.include_router(router)
app.include_router(demo_router)  # 404 unless DEMO_MODE
app.include_router(inside_router)
app.include_router(admin_router)
app.include_router(admin_edit_router)


@app.get("/api/health")
def health():
    """Database reachable, and the embedding models loaded (503 while they load at startup)."""
    with engine.connect() as conn:
        conn.execute(text("select 1"))
    if MODELS["state"] == "loading":
        return JSONResponse({"ok": False, "models": "loading"}, status_code=503)
    return {"ok": True}


# --- built React app (web/ -> app/static) ---
STATIC = ROOT / "app" / "static"
if (STATIC / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        return PlainTextResponse("not found", status_code=404)
    file = (STATIC / path).resolve()
    if path and file.is_file() and file.is_relative_to(STATIC):
        return FileResponse(file)
    if not (STATIC / "index.html").is_file():
        return PlainTextResponse("Frontend not built: run `make web` (or tasks\\web.cmd).", status_code=503)
    return FileResponse(STATIC / "index.html")
