"""
Pydantic schemas for the RAG-based Finance Co-Pilot module.

Kept in a separate module from the core transaction schemas
(`app.models.schemas`) since this is a distinct subsystem (document
knowledge base + retrieval + optional LLM generation) with its own
request/response contracts.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------
class DocumentMetadata(BaseModel):
    document_id: str
    filename: str
    file_type: str
    file_size_bytes: int
    checksum_sha256: str
    page_count: Optional[int] = None
    chunk_count: int = 0
    uploaded_at: datetime


class DocumentUploadResponse(BaseModel):
    document_id: str
    filename: str
    status: str  # "indexed" | "duplicate_skipped"
    chunks_indexed: int
    message: str


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------
class RetrievedChunk(BaseModel):
    chunk_id: str
    document_id: str
    document_name: str
    chunk_index: int
    page_number: Optional[int] = None
    similarity_score: float
    text: str


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------
FINANCIAL_CONTEXT_MAX_KEYS = 50
FINANCIAL_CONTEXT_MAX_LIST = 50
FINANCIAL_CONTEXT_MAX_TEXT = 500
FINANCIAL_CONTEXT_MAX_BYTES = 8_000


def _validate_financial_context(value: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Flat, bounded, finite metrics only. The caller supplies them, so they are never trusted
    as LedgerIQ records; they are quoted to the model as unverified input."""
    import json
    import math

    if value is None:
        return None
    if len(value) > FINANCIAL_CONTEXT_MAX_KEYS:
        raise ValueError(f"financial_context may contain at most {FINANCIAL_CONTEXT_MAX_KEYS} keys")

    def scalar(v: Any, where: str) -> Any:
        if v is None or isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            if not math.isfinite(float(v)):
                raise ValueError(f"financial_context.{where} must be a finite number")
            return v
        if isinstance(v, str):
            if len(v) > FINANCIAL_CONTEXT_MAX_TEXT:
                raise ValueError(f"financial_context.{where} is longer than {FINANCIAL_CONTEXT_MAX_TEXT} characters")
            return v
        raise ValueError(f"financial_context.{where} must be a number, text, boolean, null or a list of those")

    clean: Dict[str, Any] = {}
    for key, v in value.items():
        if not isinstance(key, str) or not 0 < len(key) <= 64:
            raise ValueError("financial_context keys must be 1–64 characters")
        if isinstance(v, list):
            if len(v) > FINANCIAL_CONTEXT_MAX_LIST:
                raise ValueError(f"financial_context.{key} may contain at most {FINANCIAL_CONTEXT_MAX_LIST} items")
            clean[key] = [scalar(item, key) for item in v]
        else:
            clean[key] = scalar(v, key)
    if len(json.dumps(clean, ensure_ascii=False)) > FINANCIAL_CONTEXT_MAX_BYTES:
        raise ValueError(f"financial_context is larger than {FINANCIAL_CONTEXT_MAX_BYTES} characters")
    return clean


class RAGQueryRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000, description="Natural-language audit/finance question.")
    top_k: int = Field(default=5, ge=1, le=20)
    financial_context: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional caller-supplied metrics (flat; numbers, text, booleans or short lists). "
                    "They are NOT verified against LedgerIQ records and are labelled as unverified "
                    "to the model; numbers in an answer must appear in the documents, the question or here.",
    )

    @field_validator("financial_context")
    @classmethod
    def _check_financial_context(cls, value):
        return _validate_financial_context(value)


class RAGQueryResponse(BaseModel):
    question: str
    answer: Optional[str] = None
    sources: List[str] = Field(default_factory=list)
    retrieved_chunks: List[RetrievedChunk] = Field(default_factory=list)
    provider: str
    model: Optional[str] = None
    grounded: bool
    generation_status: str
    # "GENERATED" | "UNAVAILABLE_NO_LLM_CONFIGURED" | "NO_RELEVANT_DOCUMENTS" | "GENERATION_FAILED"
    confidence_note: str


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------
class RAGStatusResponse(BaseModel):
    index_available: bool
    total_documents: int
    total_chunks: int
    embedding_model: str
    embedding_backend: str  # "sentence-transformers" | "tfidf-fallback"
    embedding_dimension: Optional[int] = None
    llm_provider: str
    llm_model: Optional[str] = None
    llm_configured: bool
    indexed_documents: List[DocumentMetadata]


class IndexRebuildResponse(BaseModel):
    status: str
    total_documents: int
    total_chunks: int
    embedding_backend: str
    message: str
