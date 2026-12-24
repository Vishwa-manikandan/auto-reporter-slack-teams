import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api import api_router
from app.core.config import settings
from app.db.migrate import ensure_schema
from app.db.session import Base, check_db_connection, engine

logger = logging.getLogger("auto_reporter")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    import app.models  # noqa: F401  (registers models on Base.metadata)

    Base.metadata.create_all(bind=engine)
    applied = ensure_schema(engine)
    if applied:
        logger.info("Applied schema additions: %s", ", ".join(applied))
    from app.services import email_service

    if not email_service.delivery_configured():
        logger.warning(
            "EMAIL_BACKEND is not smtp: confirmation, reset and invitation emails are only written to this log. "
            "Set EMAIL_BACKEND=smtp and SMTP_HOST before inviting real customers."
        )
    if settings.APP_BASE_URL.startswith("http://localhost"):
        logger.warning("APP_BASE_URL is %s; links in emails will only work on this machine.", settings.APP_BASE_URL)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Auto-Reporter API",
    description="Auto-Reporter for Slack Teams - status reports from Slack conversations",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")

# The UI is served from the same origin as the API, so the session cookie and
# CSRF header work without cross-site configuration.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
        "form-action 'self' https://slack.com"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response

web_dir = Path(__file__).parent.parent / "web"
if not web_dir.exists():
    web_dir = Path(os.getcwd()) / "web"


if (web_dir / "assets").exists():
    app.mount("/ui/assets", StaticFiles(directory=str(web_dir / "assets")), name="ui-assets")


@app.get("/ui")
@app.get("/ui/")
async def serve_ui():
    index_path = web_dir / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return JSONResponse(status_code=404, content={"detail": "Web UI not found"})


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/ui/")


@app.get("/health")
async def health():
    db_ok = check_db_connection()
    if db_ok:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "healthy", "database": "ok"},
        )
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "unhealthy", "database": "error"},
    )
