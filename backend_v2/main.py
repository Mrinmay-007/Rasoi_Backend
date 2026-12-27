"""The one FastAPI server: customer app routes (user_app) + admin panel routes (admin).

Run (from this folder):   uvicorn main:app --reload
"""
import asyncio
import logging
import time
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI, HTTPException, Request,Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from admin.routers import auth, catalog, dashboard, staff, settings as admin_settings
from admin.routers import orders as admin_orders
from admin.schemas import PASSWORD_MIN
from admin.security import hash_password
from database.maintenance import run_retention
from database.migrate import upgrade_to_head
from database.models import Admin
from database.session import SessionLocal, engine
from share.config import BACKEND_DIR, get_settings
from user_app.routers import menu
from user_app.routers import orders as customer_orders




import os
import secrets
import sqlite3
import tempfile
from contextlib import closing

# from fastapi import Header, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

log = logging.getLogger("rasoi")
s = get_settings()


def _check_config() -> None:
    secret = s.jwt_secret
    if len(secret) < 32 or "change" in secret.lower() or len(set(secret)) < 12:
        raise RuntimeError("Set JWT_SECRET to at least 32 random characters (python -c \"import secrets; print(secrets.token_urlsafe(48))\")")
    if s.bootstrap_password and len(s.bootstrap_password) < PASSWORD_MIN:
        raise RuntimeError(f"BOOTSTRAP_PASSWORD must be at least {PASSWORD_MIN} characters")
    if s.is_production:
        if not s.cloudinary_enabled:
            raise RuntimeError("Set all CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET")
        if "*" in s.cors_list:
            raise RuntimeError("Set explicit CORS_ORIGINS in production")


def _bootstrap_owner() -> None:
    """Create the first owner account once, from env. Later accounts are managed by the owner (Staff page)."""
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(Admin)):
            return
        if not s.bootstrap_password:
            log.warning("No admin accounts yet and BOOTSTRAP_PASSWORD is empty: create one before logging in")
            return
        db.add(Admin(username=s.bootstrap_username.strip().lower(),
                     password_hash=hash_password(s.bootstrap_password), role="owner"))
        try:
            db.commit()
        except IntegrityError:  # another instance starting at the same moment created it first
            db.rollback()


async def _retention_loop() -> None:
    await asyncio.sleep(60)
    while True:
        try:
            await anyio.to_thread.run_sync(run_retention)
        except Exception:
            log.exception("retention job failed")
        await asyncio.sleep(24 * 3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _check_config()
    if s.migrate_on_start:
        upgrade_to_head()  # development: creates / updates tables. Production: run `python -m database.migrate` as a release step
    _bootstrap_owner()
    # sync endpoints run in a thread pool: never allow more threads than database connections
    anyio.to_thread.current_default_thread_limiter().total_tokens = s.db_pool_size + s.db_max_overflow
    task = asyncio.create_task(_retention_loop())
    yield
    task.cancel()


docs_on = not s.is_production  # the API description lists every admin route: not public in production
app = FastAPI(title="Rasoi Express", version="3.1.0", lifespan=lifespan,
              docs_url="/docs" if docs_on else None, redoc_url="/redoc" if docs_on else None,
              openapi_url="/openapi.json" if docs_on else None)

_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://res.cloudinary.com; "
        "connect-src 'self'; font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def guards(request: Request, call_next):
    """Body-size limit, security headers and a Server-Timing header (compare it with the browser's Waiting time)."""
    limit = s.max_body_mb * 1024 * 1024
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return JSONResponse({"detail": "Request is too large"}, status_code=413)
    t = time.perf_counter()
    response = await call_next(request)
    h = response.headers
    h["Server-Timing"] = f"app;dur={(time.perf_counter() - t) * 1000:.0f}"
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    if s.is_production:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if not (docs_on and request.url.path in ("/docs", "/redoc")):  # the docs pages load scripts from a CDN
        h["Content-Security-Policy"] = _CSP
    return response


app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=s.cors_list,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "If-None-Match", "X-Export-Key"],
    expose_headers=["X-Total-Count", "ETag"],
)

# Admin routers first: admin "GET /api/v1/orders/{id}" (numeric id) and customer "GET /api/v1/orders/{code}"
# share a prefix, and the numeric one must be matched before the catch-all code route.
for router in (
    auth.router,
    staff.router,
    catalog.router,
    admin_orders.router,
    dashboard.router,
    admin_settings.router,
    menu.router,
    customer_orders.router,
):
    app.include_router(router)


@app.get("/health/live", tags=["ops"])
def live():
    return {"status": "ok"}


@app.get("/health/ready", tags=["ops"])
def ready():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(status_code=503, detail="Database unavailable")  # details stay in the logs
    return {"status": "ready"}


@app.get("/export/db")
def export_db(x_export_key: str = Header(default="")):
    if not s.export_key or not secrets.compare_digest(x_export_key.encode(), s.export_key.encode()):
        raise HTTPException(status_code=403, detail="Wrong or missing export key")
    if engine.url.get_backend_name() != "sqlite":
        raise HTTPException(status_code=501, detail="Database export is only supported for SQLite")

    database = engine.url.database
    if not database or database == ":memory:":
        raise HTTPException(status_code=500, detail="SQLite database file is unavailable")

    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    with closing(sqlite3.connect(database)) as src, closing(sqlite3.connect(path)) as dst:
        src.backup(dst)
    return FileResponse(path, filename="backup.db", background=BackgroundTask(os.remove, path))

class SPAStaticFiles(StaticFiles):
    """Serves a built single-page app: hashed files under /assets are cached for a year, everything else is
    revalidated, and an unknown path without a file extension (a deep link such as /orders) gets index.html."""

    async def get_response(self, path, scope):
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code != 404 or "." in path.rsplit("/", 1)[-1]:
                raise
            response = await super().get_response("index.html", scope)
        immutable = path.startswith("assets/")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if immutable else "no-cache"
        return response


# ---- static files (mounted last; "/" catches everything that is left) ----
from pathlib import Path  # noqa: E402

admin_dist = Path(s.admin_dist_dir) if s.admin_dist_dir else BACKEND_DIR.parent / "admin" / "dist"
site_dist = Path(s.site_dist_dir) if s.site_dist_dir else BACKEND_DIR.parent / "user" / "dist"

if not s.is_production:  # development photo uploads; production uses Cloudinary
    s.upload_path.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=s.upload_path), name="local-media")
if admin_dist.is_dir():
    app.mount("/admin", SPAStaticFiles(directory=admin_dist, html=True), name="admin-panel")
if site_dist.is_dir():
    app.mount("/", SPAStaticFiles(directory=site_dist, html=True), name="customer-app")
