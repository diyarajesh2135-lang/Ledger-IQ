"""
Pydantic schemas for the RAG-based Finance Co-Pilot module.

Kept in a separate module from the core transaction schemas
(`app.models.schemas`) since this is a distinct subsystem (document
knowledge base + retrieval + optional LLM generation) with its own
request/response contracts.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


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
class RAGQueryRequest(BaseModel):
    question: str = Field(..., min_length=3, description="Natural-language audit/finance question.")
    top_k: int = Field(default=5, ge=1, le=20)
    financial_context: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional structured metrics (e.g. from the /analysis pipeline) "
                    "to ground the answer in the user's actual financial data.",
    )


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
