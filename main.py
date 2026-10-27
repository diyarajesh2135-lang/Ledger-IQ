"""
AI Finance Co-Pilot — backend foundation.

FastAPI application entrypoint. This phase implements only:
  - health check
  - data ingestion (upload + validation + preprocessing)

Later stages (classification, anomaly detection, analytics, risk, RAG,
SHAP, audit assistance, reporting) will register their own routers here
without touching this file's structure.
"""
import time
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import analysis, audit, health, invoices, rag_documents, reports, security, upload
from app.config import get_settings
from app.core.exceptions import AppError, app_error_handler, unhandled_exception_handler
from app.logging_config import configure_logging, get_logger
from app.dependencies.security import auth_enabled
from app.services import auth_service, rate_limit_service, security_logging_service

configure_logging()
logger = get_logger(__name__)
settings = get_settings()

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Intelligent Financial Management and Audit Assistance for Startups "
        "and Chartered Accountants — backend foundation (Phase II)."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    request.state.request_id = uuid4().hex
    settings_override = app.dependency_overrides.get(get_settings)
    request_settings = settings_override() if settings_override else get_settings()
    if not rate_limit_service.check(request, "global", settings=request_settings):
        return JSONResponse(status_code=429, content={"error": "RateLimitExceeded", "message": "Request rate limit exceeded.", "details": {}})
    path = request.url.path
    protected = ("/datasets", "/analysis", "/invoices", "/rag", "/audit", "/reports", "/security")
    exempt = ("/auth/register", "/auth/login")
    if auth_enabled(request_settings) and path.startswith(request_settings.API_PREFIX) and any(path.startswith(request_settings.API_PREFIX + item) for item in protected) and not any(path.startswith(request_settings.API_PREFIX + item) for item in exempt):
        authorization = request.headers.get("authorization", "")
        if not authorization.lower().startswith("bearer "):
            security_logging_service.record_event("AUTHENTICATION_FAILURE", "BLOCKED", "missing bearer token", request=request, settings=request_settings)
            return JSONResponse(status_code=401, content={"detail": "Authentication required."})
        try:
            request.state.user = auth_service.decode_access_token(authorization.split(" ", 1)[1], request_settings)
        except Exception:
            security_logging_service.record_event("AUTHENTICATION_FAILURE", "BLOCKED", "invalid or expired token", request=request, settings=request_settings)
            return JSONResponse(status_code=401, content={"detail": "Invalid or expired access token."})
    response = await call_next(request)
    duration_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "%s %s -> %d (%.1f ms)",
        request.method, request.url.path, response.status_code, duration_ms,
    )
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    return response


app.include_router(health.router, prefix=settings.API_PREFIX)
app.include_router(upload.router, prefix=settings.API_PREFIX)
app.include_router(analysis.router, prefix=settings.API_PREFIX)
app.include_router(rag_documents.router, prefix=settings.API_PREFIX)
app.include_router(invoices.router, prefix=settings.API_PREFIX)
app.include_router(audit.router, prefix=settings.API_PREFIX)
app.include_router(reports.router, prefix=settings.API_PREFIX)
app.include_router(security.router, prefix=settings.API_PREFIX)


@app.get("/", tags=["Root"], summary="Root endpoint")
def root():
    return {
        "message": f"{settings.APP_NAME} backend is running.",
        "docs": "/docs",
        "health": f"{settings.API_PREFIX}/health",
    }
