"""
Application configuration.

Centralizes all configurable values (paths, limits, feature flags) so the
codebase never hardcodes deployment-sensitive values. Values can be overridden
via environment variables or a `.env` file placed in `backend/`.
"""
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # General
    APP_NAME: str = "LedgerIQ"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"
    API_PREFIX: str = "/api/v1"

    # CORS and host security
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    ALLOWED_HOSTS: List[str] = ["localhost", "127.0.0.1"]

    # Security. Every data endpoint requires a signed-in user (enforced per route).
    # Kept for backward compatibility of .env files; it no longer disables auth.
    SECURITY_ENFORCE_AUTH: bool = True
    JWT_SECRET_KEY: Optional[str] = None
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    JWT_ALGORITHM: str = "HS256"
    RATE_LIMIT: int = 60
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    # Reverse proxies whose X-Forwarded-For header is believed (exact peer IPs). Empty:
    # the header is ignored and the TCP peer address identifies the client.
    TRUSTED_PROXIES: List[str] = []

    # File upload constraints
    ALLOWED_UPLOAD_EXTENSIONS: List[str] = [".csv", ".xlsx", ".xls"]
    MAX_UPLOAD_SIZE_MB: int = 25
    MAX_ROWS_PER_UPLOAD: int = 200_000

    # Storage paths (relative to backend/)
    DATA_DIR: Path = BACKEND_ROOT / "data"
    UPLOAD_DIR: Path = BACKEND_ROOT / "data" / "uploads"
    PROCESSED_DIR: Path = BACKEND_ROOT / "data" / "processed"
    SAMPLE_DIR: Path = BACKEND_ROOT / "data" / "sample"

    # Logging
    LOG_DIR: Path = BACKEND_ROOT / "logs"
    LOG_LEVEL: str = "INFO"

    # Database placeholder
    DATABASE_URL: str = "postgresql://ca_copilot:ca_copilot@localhost:5432/ca_copilot"

    # RAG Finance Co-Pilot
    RAG_DOCUMENTS_DIR: Path = BACKEND_ROOT / "data" / "rag" / "documents"
    RAG_INDEX_DIR: Path = BACKEND_ROOT / "data" / "rag" / "index"
    RAG_ALLOWED_EXTENSIONS: List[str] = [".txt", ".pdf", ".docx"]
    EMBEDDING_MODEL_NAME: str = "sentence-transformers/all-MiniLM-L6-v2"
    RAG_DEFAULT_TOP_K: int = 5
    RAG_CHUNK_SIZE: int = 600
    RAG_CHUNK_OVERLAP: int = 100
    RAG_ALLOW_HASHING_FALLBACK: bool = True
    RAG_EMBEDDING_BACKEND: str = "auto"  # auto | sentence-transformers | hashing
    RAG_MIN_SIMILARITY: float = 0.2  # passages below this are not treated as relevant evidence

    # Optional LLM provider (openai | groq | openai_compatible). Leave unset to
    # run fully offline: every audit check is deterministic and still works.
    LLM_PROVIDER: Optional[str] = None
    LLM_API_KEY: Optional[str] = None
    LLM_MODEL: Optional[str] = None  # defaults per provider (openai: gpt-6-luna, groq: openai/gpt-oss-120b)
    LLM_BASE_URL: Optional[str] = None  # required for openai_compatible
    LLM_TIMEOUT_SECONDS: float = 30.0
    LLM_MAX_RETRIES: int = 2
    LLM_PRICE_INPUT_PER_1M: Optional[float] = None  # USD, optional, for cost tracking
    LLM_PRICE_OUTPUT_PER_1M: Optional[float] = None
    LLM_MAX_POLICY_CHECKS: int = 10  # cap on AI policy interpretations per audit
    LLM_REASONING_EFFORT: Optional[str] = None  # e.g. "low" for reasoning models (gpt-6-luna, gpt-oss); sent only when set

    # Invoice OCR image preprocessing: "baseline" (resize, denoise, CLAHE, Otsu, deskew) or
    # "adaptive" (Phase 9D quality-triggered pipeline; lower CER on CORD v2, ~70% slower).
    OCR_PREPROCESSING: str = "baseline"

    # Audit engine
    AUDIT_WORKERS: int = 2
    AUDIT_DOCUMENT_THRESHOLD_INR: float = 10_000.0  # supporting-document rule applies above this

    def ensure_directories(self) -> None:
        for path in (
            self.DATA_DIR,
            self.UPLOAD_DIR,
            self.PROCESSED_DIR,
            self.SAMPLE_DIR,
            self.LOG_DIR,
            self.RAG_DOCUMENTS_DIR,
            self.RAG_INDEX_DIR,
            self.DATA_DIR / "security",
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
