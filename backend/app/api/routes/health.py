"""Health-check endpoint."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.models.schemas import HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        app_name=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/ready", summary="Readiness: database and storage are usable")
def readiness(settings: Settings = Depends(get_settings)):
    from fastapi.responses import JSONResponse

    from app import db

    checks = {}
    try:
        with db.connect(settings) as conn:
            conn.execute("SELECT 1").fetchone()
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001
        checks["database"] = "unavailable"
    for name, path in (("processed_data", settings.PROCESSED_DIR), ("knowledge_base", settings.RAG_DOCUMENTS_DIR)):
        checks[name] = "ok" if path.exists() and path.is_dir() else "missing"
    ready = all(v == "ok" for v in checks.values())
    return JSONResponse(status_code=200 if ready else 503, content={"ready": ready, "checks": checks})
