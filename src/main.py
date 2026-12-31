"""Application assembly: middleware, static pages, and lifespan wiring.

Route modules live in :mod:`src.routes`; collectors in :mod:`src.collectors`;
retention maintenance in :mod:`src.retention`; write paths and the dashboard
cache in :mod:`src.stats_service`.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from src import collectors, config
from src.auth import (
    AccessContext,
    authorization_context,
    bind_access_context,
    is_auth_enabled,
    reset_access_context,
    validate_auth_configuration,
)
from src.config import env_flag
from src.coverart import cover_art_service
from src.database import init_db
from src.instance_lock import database_instance_lock
from src.listenbrainz_ingest import load_ingest_config
from src.privacy_ops import IMPORT_MAX_PAYLOAD_BYTES
from src.request_limits import PrivacyImportBodyLimitMiddleware, route_relative_path
from src.retention import (
    retention_maintenance_loop,
    run_startup_retention_purge,
)
from src.routes import listenbrainz, privacy, servers, stats, supporter, system
from src.runtime_state import runtime_state
from src.supporter import log_startup_notice
from src.version import APP_VERSION, PROJECT_NAME
from src.viewer_tokens import AuthStoreUnavailableError

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

OPENAPI_ENABLED = env_flag("OPENAPI_ENABLED", default=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ingest_config = load_ingest_config()
    validate_auth_configuration(ingest_config.token if ingest_config else None)
    with database_instance_lock(config.DATABASE_PATH):
        logger.info("Initializing database...")
        await init_db()
        try:
            await log_startup_notice()
        except Exception as exc:
            logger.warning("Supporter startup check skipped (type=%s)", type(exc).__name__)
        await run_startup_retention_purge()
        retention_task = asyncio.create_task(retention_maintenance_loop())
        try:
            try:
                await collectors.reconcile_collectors()
            except Exception as exc:
                runtime_state.client_initialized = False
                logger.error("Collector initialization failed (type=%s)", type(exc).__name__)
            yield
        finally:
            logger.info("Shutting down background task...")
            retention_task.cancel()
            try:
                await retention_task
            except asyncio.CancelledError:
                logger.info("Retention maintenance task cancelled.")
            finally:
                try:
                    await collectors.collector_manager.stop_all()
                finally:
                    runtime_state.polling_task = None
                    await cover_art_service.aclose()


app = FastAPI(
    title=PROJECT_NAME,
    description=(
        "Aggregate Navidrome playback activity across clients, devices, users, "
        "and servers."
    ),
    version=APP_VERSION,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url="/openapi.json" if OPENAPI_ENABLED else None,
)

ALWAYS_AUTH_EXEMPT_PATHS = frozenset(
    {
        "/health",
        "/health/ready",
        "/api/auth/login",
        "/api/auth/status",
        "/1/submit-listens",
        "/1/validate-token",
    }
)


def _metrics_require_auth() -> bool:
    """Return True when /metrics should follow dashboard authentication."""
    return env_flag("STATS_METRICS_AUTH", default=False)


def _is_auth_exempt(path: str) -> bool:
    if path in ALWAYS_AUTH_EXEMPT_PATHS:
        return True
    if path == "/metrics":
        return not _metrics_require_auth()
    return False


def _request_path(request: Request) -> str:
    return route_relative_path(
        request.url.path,
        str(request.scope.get("root_path", "")),
    )


def _viewer_path_allowed(request: Request) -> bool:
    """Limit viewer requests to read-only statistics endpoints."""

    path = _request_path(request)
    if path in {"/", "/review", "/review/", "/history", "/history/", "/api/about", "/api/auth/logout"}:
        return True
    if path.startswith("/static/"):
        return True
    if path == "/api/stats/client-detail":
        return request.method == "POST"
    if path.startswith("/api/stats/") or path == "/api/coverart":
        return request.method in {"GET", "HEAD"}
    return False


def _apply_viewer_query_scope(request: Request, access: AccessContext) -> bool:
    """Inject fixed viewer filters; return False for an attempted scope escape."""

    path = _request_path(request)
    if not (path.startswith("/api/stats/") or path == "/api/coverart"):
        return True
    pairs = parse_qsl(request.scope.get("query_string", b"").decode(), keep_blank_values=True)
    constraints = {"source_id": access.source_id}
    if path != "/api/coverart":
        constraints["username"] = access.username
    for name, required in constraints.items():
        if required is None:
            continue
        values = [value for key, value in pairs if key == name]
        if values and any(value != required for value in values):
            return False
        pairs = [(key, value) for key, value in pairs if key != name]
        pairs.append((name, required))
    request.scope["query_string"] = urlencode(pairs, doseq=True).encode()
    return True


def _with_security_headers(response: Response) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "font-src 'self' data:; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    )
    return response


# Starlette prepends middleware, so auth and security declared below run before
# the body limiter. Unauthorized imports therefore never consume the payload.
app.add_middleware(
    PrivacyImportBodyLimitMiddleware,
    max_bytes=IMPORT_MAX_PAYLOAD_BYTES,
    apply_headers=_with_security_headers,
)


_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _normalize_host_netloc(netloc: str) -> str:
    lowered = netloc.strip().lower()
    if lowered.endswith(":80"):
        return lowered[:-3]
    if lowered.endswith(":443"):
        return lowered[:-4]
    return lowered


def _csrf_origin_allowed(request: Request, access: AccessContext) -> bool:
    """Reject cross-site cookie-authenticated mutations using Origin / Sec-Fetch-Site."""
    if request.method not in _MUTATING_METHODS:
        return True
    if access.auth_method == "bearer":
        return True

    sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
    if sec_fetch_site == "cross-site":
        return False

    origin = request.headers.get("origin", "").strip()
    if not origin:
        return True
    if origin.lower() == "null":
        return False

    origin_netloc = urlsplit(origin).netloc.lower()
    if not origin_netloc:
        return False

    expected_hosts: set[str] = set()
    xf_host = request.headers.get("x-forwarded-host", "").strip()
    if xf_host:
        first_hop = xf_host.split(",", 1)[0].strip().lower()
        if first_hop:
            expected_hosts.add(first_hop)
            expected_hosts.add(_normalize_host_netloc(first_hop))
    host_header = request.headers.get("host", "").strip().lower()
    if host_header:
        expected_hosts.add(host_header)
        expected_hosts.add(_normalize_host_netloc(host_header))
    base_netloc = urlsplit(str(request.base_url)).netloc.lower()
    if base_netloc:
        expected_hosts.add(base_netloc)
        expected_hosts.add(_normalize_host_netloc(base_netloc))

    return (
        origin_netloc in expected_hosts
        or _normalize_host_netloc(origin_netloc) in expected_hosts
    )


@app.middleware("http")
async def stats_auth_middleware(request: Request, call_next):
    path = _request_path(request)
    try:
        auth_enabled = is_auth_enabled()
    except AuthStoreUnavailableError:
        return JSONResponse(
            {"detail": "Authentication store temporarily unavailable"},
            status_code=503,
        )
    if not auth_enabled:
        context_token = bind_access_context(AccessContext(level="admin"))
        try:
            return await call_next(request)
        finally:
            reset_access_context(context_token)

    if _is_auth_exempt(path):
        return await call_next(request)
    try:
        access = authorization_context(request)
    except AuthStoreUnavailableError:
        return JSONResponse(
            {"detail": "Authentication store temporarily unavailable"},
            status_code=503,
        )
    if access is not None:
        if not _csrf_origin_allowed(request, access):
            return JSONResponse({"detail": "Forbidden"}, status_code=403)
        if access.level == "viewer":
            if not _viewer_path_allowed(request):
                if path in {"/settings", "/settings/"} and request.method in {"GET", "HEAD"}:
                    root_prefix = str(request.scope.get("root_path", "")).rstrip("/")
                    target = f"{root_prefix}/" if root_prefix else "/"
                    return RedirectResponse(url=target, status_code=303)
                return JSONResponse({"detail": "Forbidden"}, status_code=403)
            if not _apply_viewer_query_scope(request, access):
                return JSONResponse({"detail": "Forbidden"}, status_code=403)
        context_token = bind_access_context(access)
        try:
            return await call_next(request)
        finally:
            reset_access_context(context_token)
    if path in ("/docs", "/redoc", "/openapi.json"):
        if not OPENAPI_ENABLED:
            return await call_next(request)
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    if path.startswith("/api/") or path == "/metrics":
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    return _with_security_headers(response)


app.add_middleware(GZipMiddleware, minimum_size=500)


@app.exception_handler(AuthStoreUnavailableError)
async def auth_store_unavailable_handler(
    _request: Request,
    _exc: AuthStoreUnavailableError,
):
    return JSONResponse(
        status_code=503,
        content={"detail": "Authentication store temporarily unavailable"},
    )


@app.exception_handler(ValueError)
async def validation_error_handler(_request: Request, exc: ValueError):
    """Translate domain validation failures into client errors."""
    return JSONResponse(status_code=422, content={"detail": str(exc)})


_REVALIDATE_CACHE_HEADERS = {"Cache-Control": "no-cache"}


class _RevalidatingStaticFiles(StaticFiles):
    """Require ETag revalidation so container upgrades never mix stale JS/CSS."""

    def file_response(
        self,
        full_path,
        stat_result,
        scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(
            full_path,
            stat_result,
            scope,
            status_code=status_code,
        )
        response.headers.setdefault("Cache-Control", "no-cache")
        return response


def _revalidating_file_response(file_path: str) -> FileResponse:
    return FileResponse(file_path, headers=_REVALIDATE_CACHE_HEADERS)


STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(STATIC_DIR):
    app.mount(
        "/static",
        _RevalidatingStaticFiles(directory=STATIC_DIR),
        name="static",
    )


@app.get("/", include_in_schema=False)
async def root():
    index_file = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_file):
        return _revalidating_file_response(index_file)
    return {"message": "Dashboard not found"}


@app.get("/history", include_in_schema=False)
async def history_page():
    return _revalidating_file_response(os.path.join(STATIC_DIR, "history.html"))


@app.get("/review", include_in_schema=False)
async def review_page():
    review_file = os.path.join(STATIC_DIR, "review.html")
    if os.path.exists(review_file):
        return _revalidating_file_response(review_file)
    raise HTTPException(status_code=404, detail="Review page not found")


@app.get("/settings", include_in_schema=False)
async def settings_page():
    settings_file = os.path.join(STATIC_DIR, "settings.html")
    if os.path.exists(settings_file):
        return _revalidating_file_response(settings_file)
    raise HTTPException(status_code=404, detail="Settings page not found")


if OPENAPI_ENABLED:

    @app.get("/docs", include_in_schema=False)
    @app.get("/redoc", include_in_schema=False)
    async def api_reference_page():
        docs_file = os.path.join(STATIC_DIR, "api-docs.html")
        if os.path.exists(docs_file):
            return _revalidating_file_response(docs_file)
        raise HTTPException(status_code=404, detail="API reference not found")


app.include_router(system.router)
app.include_router(stats.router)
app.include_router(privacy.router)
app.include_router(servers.router)
app.include_router(supporter.router)
app.include_router(listenbrainz.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=39421, access_log=False)
