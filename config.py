"""
Application configuration.

Centralizes all configurable values (paths, limits, feature flags) so the
rest of the codebase never hardcodes them. Values can be overridden via
environment variables or a `.env` file placed in `backend/`.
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
    APP_NAME: str = "AI Finance Co-Pilot"
    APP_VERSION: str = "0.1.0-phase2-foundation"
    ENVIRONMENT: str = "development"
    API_PREFIX: str = "/api/v1"

    # CORS (Streamlit / any local frontend during dev)
    CORS_ORIGINS: List[str] = ["*"]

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

    # Phase 7 security
    SECURITY_ENFORCE_AUTH: bool = False
    JWT_SECRET_KEY: Optional[str] = None
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    RATE_LIMIT: int = 120
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    # Database (placeholder for a later stage — not connected to yet in this
    # foundation phase; kept here so later stages don't need a config rewrite)
    DATABASE_URL: str = "postgresql://ca_copilot:ca_copilot@localhost:5432/ca_copilot"

    # RAG Finance Co-Pilot
    RAG_DOCUMENTS_DIR: Path = BACKEND_ROOT / "data" / "rag" / "documents"
    RAG_INDEX_DIR: Path = BACKEND_ROOT / "data" / "rag" / "index"
    RAG_ALLOWED_EXTENSIONS: List[str] = [".txt", ".pdf", ".docx"]
    EMBEDDING_MODEL_NAME: str = "sentence-transformers/all-MiniLM-L6-v2"
    RAG_DEFAULT_TOP_K: int = 5
    RAG_CHUNK_SIZE: int = 600
    RAG_CHUNK_OVERLAP: int = 100

    # LLM provider for grounded generation (optional — see llm_provider.py).
    # When unset, RAG queries still perform full retrieval and return
    # grounded_status="UNAVAILABLE_NO_LLM_CONFIGURED" with the retrieved
    # evidence rather than fabricating an answer.
    LLM_PROVIDER: Optional[str] = None  # "groq" | "openai" | "gemini" | None
    LLM_API_KEY: Optional[str] = None
    LLM_MODEL: Optional[str] = "llama-3.3-70b-versatile"

    def ensure_directories(self) -> None:
        for path in (self.DATA_DIR, self.UPLOAD_DIR, self.PROCESSED_DIR,
                     self.SAMPLE_DIR, self.LOG_DIR, self.RAG_DOCUMENTS_DIR,
                     self.RAG_INDEX_DIR):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
