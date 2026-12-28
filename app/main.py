import asyncio
import html
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api import api_router
from app.core.config import settings
from app.db.migrate import run_migrations
from app.db.session import check_db_connection, engine

logger = logging.getLogger("auto_reporter")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    import app.models  # noqa: F401  (registers models on Base.metadata)

    if settings.RUN_MIGRATIONS_ON_START:
        run_migrations(engine)
    from app.services import email_service

    if not email_service.delivery_configured():
        logger.warning(
            "EMAIL_BACKEND is not smtp: confirmation, reset and invitation emails are only written to this log. "
            "Set EMAIL_BACKEND=smtp and SMTP_HOST before inviting real customers."
        )
    if settings.APP_BASE_URL.startswith("http://localhost"):
        logger.warning("APP_BASE_URL is %s; links in emails will only work on this machine.", settings.APP_BASE_URL)
    task = None
    if settings.SCHEDULER_ENABLED:
        from app.db.session import SessionLocal
        from app.services import scheduler

        task = asyncio.create_task(scheduler.run_forever(SessionLocal))
    yield
    if task is not None:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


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


PAGES = web_dir / "pages"
LEGAL_TITLES = {"privacy": "Privacy policy", "terms": "Terms of use"}


@app.get("/", include_in_schema=False)
async def root(request: Request):
    # Signed-in people go straight to the app; everyone else sees the front page.
    if request.cookies.get(settings.SESSION_COOKIE_NAME) or not (PAGES / "home.html").exists():
        return RedirectResponse(url="/ui/")
    return FileResponse(str(PAGES / "home.html"))


@app.get("/privacy", include_in_schema=False)
@app.get("/terms", include_in_schema=False)
async def legal_page(request: Request):
    name = request.url.path.strip("/")
    body = (PAGES / f"{name}.html").read_text(encoding="utf-8")
    contact = settings.CONTACT_EMAIL.strip()
    page = (PAGES / "legal.html").read_text(encoding="utf-8")
    page = page.replace("{{TITLE}}", LEGAL_TITLES[name]).replace("{{BODY}}", body)
    page = page.replace("{{OPERATOR}}", html.escape(settings.OPERATOR_NAME.strip() or "the team that runs this Auto-Reporter server"))
    page = page.replace("{{CONTACT}}", f'<a href="mailto:{html.escape(contact)}">{html.escape(contact)}</a>' if contact else "ask the people who gave you access")
    return HTMLResponse(page)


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
