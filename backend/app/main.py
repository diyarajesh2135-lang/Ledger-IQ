"""LedgerIQ API entrypoint.

Routers: health; imports (staged CSV import); workspace (audits, runs, findings,
reviews, transactions, reconciliation, report generation); library (overview,
report library, transactions explorer, organisation, diagnostics); policies
(documents, rule review); assistant; invoices; analysis; security; legacy upload.
"""
import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.routes import analysis, assistant, books, demo, gst, health, imports, invoices, library, policies, rag_documents, security, upload, workspace
from app.audit import store as audit_store
from app import db
from app.config import get_settings
from app.core.exceptions import AppError, app_error_handler, unhandled_exception_handler
from app.logging_config import configure_logging, get_logger, request_id_var
from app.services import rate_limit_service

configure_logging()
logger = get_logger(__name__)
settings = get_settings()

@asynccontextmanager
async def lifespan(_: FastAPI):
    from app.services.auth_service import assert_production_secrets
    assert_production_secrets(settings)
    version = db.migrate(settings)
    interrupted = audit_store.mark_interrupted(settings)
    from app.audit.workspace import backfill_legacy_audits
    created = backfill_legacy_audits(settings)
    logger.info("Database ready (schema v%d); %d interrupted audit(s) marked failed; %d audit workspace(s) created for earlier runs",
                version, interrupted, created)
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Evidence-based audit assistance for small-business books.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if settings.ENVIRONMENT.lower() == "production":
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.ALLOWED_HOSTS)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    incoming = request.headers.get("x-request-id", "")
    request.state.request_id = incoming if incoming.isalnum() and len(incoming) <= 64 else uuid4().hex
    token = request_id_var.set(request.state.request_id[:12])
    try:
        path = request.url.path
        sensitive = ("/upload", "/invoices/upload", "/rag/documents", "/rag/query", "/reports/", "/imports")
        if any(item in path for item in sensitive) and not rate_limit_service.check(request, "sensitive", settings=settings):
            return JSONResponse(status_code=429, content={"error": "RateLimitExceeded", "message": "Request rate limit exceeded.", "details": {}})
        # Authentication and organisation checks are enforced per route through the
        # get_current_user dependency, so every data endpoint is protected.
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Request-ID"] = request.state.request_id
        logger.info("%s %s -> %d (%.1f ms)", request.method, path, response.status_code, (time.perf_counter() - start) * 1000)
        return response
    finally:
        request_id_var.reset(token)


app.include_router(health.router, prefix=settings.API_PREFIX)
app.include_router(demo.router, prefix=settings.API_PREFIX)
app.include_router(gst.router, prefix=settings.API_PREFIX)
app.include_router(books.router, prefix=settings.API_PREFIX)
app.include_router(upload.router, prefix=settings.API_PREFIX)
app.include_router(analysis.router, prefix=settings.API_PREFIX)
app.include_router(rag_documents.router, prefix=settings.API_PREFIX)
app.include_router(invoices.router, prefix=settings.API_PREFIX)
app.include_router(imports.router, prefix=settings.API_PREFIX)
app.include_router(workspace.router, prefix=settings.API_PREFIX)
app.include_router(library.router, prefix=settings.API_PREFIX)
app.include_router(policies.router, prefix=settings.API_PREFIX)
app.include_router(assistant.router, prefix=settings.API_PREFIX)
app.include_router(security.router, prefix=settings.API_PREFIX)


@app.get("/", tags=["Root"], summary="Root endpoint")
def root():
    return {
        "message": f"{settings.APP_NAME} backend is running.",
        "docs": "/docs",
        "health": f"{settings.API_PREFIX}/health",
    }
