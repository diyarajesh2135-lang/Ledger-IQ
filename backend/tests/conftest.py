"""Test isolation: every test session writes to a throw-away data directory.

Previously the suite wrote uploads, audits and reports into the real
backend/data folder. The environment variables below are set before the
application imports its settings, so nothing touches real data.
"""
import os
import secrets
import shutil
import tempfile
from pathlib import Path

_ROOT = Path(tempfile.mkdtemp(prefix="ledgeriq-tests-"))
os.environ.update({
    "DATA_DIR": str(_ROOT / "data"),
    "UPLOAD_DIR": str(_ROOT / "data" / "uploads"),
    "PROCESSED_DIR": str(_ROOT / "data" / "processed"),
    "LOG_DIR": str(_ROOT / "logs"),
    "RAG_DOCUMENTS_DIR": str(_ROOT / "data" / "rag" / "documents"),
    "RAG_INDEX_DIR": str(_ROOT / "data" / "rag" / "index"),
    "JWT_SECRET_KEY": secrets.token_urlsafe(32),
    "LLM_PROVIDER": "",
    "LLM_API_KEY": "",
    "ENVIRONMENT": "test",
    # Deterministic, offline embeddings (no model download) for the test suite.
    "RAG_EMBEDDING_BACKEND": "hashing",
})

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from app.services import rate_limit_service
    rate_limit_service.reset()
    yield
    rate_limit_service.reset()


@pytest.fixture
def settings():
    from app.config import get_settings
    return get_settings()


@pytest.fixture
def fake_llm(settings):
    from app.audit.jobs import AuditJobs, set_jobs
    from helpers import FakeLLM
    provider = FakeLLM()
    runner = AuditJobs(settings, provider_factory=lambda: provider)
    set_jobs(runner)
    yield provider
    runner.shutdown()
    set_jobs(None)


@pytest.fixture
def no_llm(settings):
    from app.audit.jobs import AuditJobs, set_jobs
    from app.services.llm_provider import NullLLMProvider
    runner = AuditJobs(settings, provider_factory=lambda: NullLLMProvider())
    set_jobs(runner)
    yield runner
    runner.shutdown()
    set_jobs(None)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_ROOT, ignore_errors=True)
