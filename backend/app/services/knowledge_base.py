"""Policy knowledge base: indexing and organisation-scoped retrieval.

Fixes three problems in the previous flow:

1. Uploaded documents were never searchable until someone called a separate
   "rebuild" endpoint. Uploads now index immediately.
2. Retrieval searched every organisation's documents. Results are now
   filtered to the caller's organisation.
3. Indexing failed outright when the neural embedding model was not
   installed. The embedding service now falls back to a deterministic lexical
   model and the index records which backend built it, so a backend change
   triggers a rebuild instead of silently mixing incompatible vectors.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings
from app.logging_config import get_logger
from app.services import rag_document_store
from app.services.rag_chunking_service import chunk_document_text
from app.services.rag_document_service import extract_text
from app.services.rag_embedding_service import RAGEmbeddingService
from app.services.rag_vector_store import RAGVectorStore

logger = get_logger(__name__)

INFO_FILENAME = "index_info.json"
_lock = threading.RLock()
_embedders: Dict[str, RAGEmbeddingService] = {}


def embedder(settings: Optional[Settings] = None) -> RAGEmbeddingService:
    """Process-wide embedding service (model load is expensive)."""
    settings = settings or get_settings()
    key = f"{settings.EMBEDDING_MODEL_NAME}|{settings.RAG_INDEX_DIR}"
    with _lock:
        if key not in _embedders:
            _embedders[key] = RAGEmbeddingService(settings=settings)
        return _embedders[key]


def _info_path(settings: Settings) -> Path:
    return Path(settings.RAG_INDEX_DIR) / INFO_FILENAME


def _read_info(settings: Settings) -> Dict[str, Any]:
    try:
        return json.loads(_info_path(settings).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _documents_fingerprint(records: List[Dict[str, Any]]) -> str:
    joined = "|".join(sorted(f"{r['document_id']}:{r.get('checksum_sha256', '')}" for r in records))
    return hashlib.sha256(joined.encode()).hexdigest()


def rebuild(settings: Optional[Settings] = None, embedding_service: Optional[RAGEmbeddingService] = None) -> Dict[str, Any]:
    """Re-extract, chunk and embed every stored document into a fresh index."""
    settings = settings or get_settings()
    service = embedding_service or embedder(settings)
    with _lock:
        records = rag_document_store.list_metadata(settings)
        store = RAGVectorStore(settings=settings, dimension=service.dimension, auto_load=False)
        for record in records:
            raw_path = Path(record.get("raw_document_path", ""))
            if not raw_path.exists():
                logger.warning("Skipping knowledge document %s: stored file is missing", record.get("document_id"))
                continue
            text, _ = extract_text(raw_path.read_bytes(), record["filename"], record.get("file_type") or raw_path.suffix)
            chunks = chunk_document_text(text, record["document_id"], settings)
            for chunk in chunks:
                chunk["document_name"] = record["filename"]
            added = store.add_embeddings(service.embed_chunks(chunks))
            if record.get("chunk_count") != added:
                record["chunk_count"] = added
                rag_document_store.save_metadata(record, settings)
        store.save()
        info = {
            "backend": getattr(service, "backend", "sentence-transformers"),
            "model": settings.EMBEDDING_MODEL_NAME,
            "dimension": service.dimension,
            "documents_fingerprint": _documents_fingerprint(records),
            "vector_count": store.vector_count,
        }
        _info_path(settings).write_text(json.dumps(info, indent=2), encoding="utf-8")
        logger.info("Knowledge base indexed: %d documents, %d passages, backend=%s", len(records), store.vector_count, info["backend"])
        return info


def ensure_current(settings: Optional[Settings] = None, embedding_service: Optional[RAGEmbeddingService] = None) -> Dict[str, Any]:
    """Rebuild the index if documents or the embedding backend changed."""
    settings = settings or get_settings()
    service = embedding_service or embedder(settings)
    with _lock:
        info = _read_info(settings)
        records = rag_document_store.list_metadata(settings)
        expected = {
            "backend": getattr(service, "backend", "sentence-transformers"),
            "dimension": service.dimension,
            "documents_fingerprint": _documents_fingerprint(records),
        }
        if any(info.get(k) != v for k, v in expected.items()):
            return rebuild(settings, service)
        return info


def organisation_documents(organization_id: Optional[str], settings: Optional[Settings] = None) -> List[Dict[str, Any]]:
    settings = settings or get_settings()
    return [r for r in rag_document_store.list_metadata(settings) if r.get("organization_id") == organization_id]


def corpus_fingerprint(organization_id: Optional[str], settings: Optional[Settings] = None) -> str:
    """Identity of the documents an audit could consult (part of the cache key)."""
    docs = organisation_documents(organization_id, settings)
    return _documents_fingerprint(docs) if docs else "none"


def retrieve(
    question: str,
    organization_id: Optional[str],
    top_k: int = 5,
    settings: Optional[Settings] = None,
    embedding_service: Optional[RAGEmbeddingService] = None,
    min_similarity: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Top passages from this organisation's documents only."""
    settings = settings or get_settings()
    allowed = {d["document_id"]: d for d in organisation_documents(organization_id, settings)}
    if not allowed or not question.strip():
        return []
    service = embedding_service or embedder(settings)
    ensure_current(settings, service)
    store = RAGVectorStore(settings=settings, dimension=service.dimension)
    if store.vector_count == 0:
        return []
    vector = service.embed_chunks([{"text": question}])[0]["embedding"]
    # Over-fetch, then keep only this organisation's passages.
    matches = store.search(vector, top_k=min(store.vector_count, max(top_k * 8, 40)))
    threshold = settings.RAG_MIN_SIMILARITY if min_similarity is None else min_similarity
    results = []
    for match in matches:
        doc = allowed.get(match.get("document_id"))
        if doc is None or float(match["similarity_score"]) < threshold:
            continue
        results.append({
            "document_id": match["document_id"],
            "document_name": doc["filename"],
            "chunk_id": match["chunk_id"],
            "chunk_index": match["chunk_index"],
            "text": match["text"],
            "similarity_score": round(float(match["similarity_score"]), 4),
        })
        if len(results) >= top_k:
            break
    return results


class OrganisationRetriever:
    """Adapter giving RAGService an organisation-scoped retrieval backend."""

    def __init__(self, organization_id: Optional[str], settings: Optional[Settings] = None) -> None:
        self.organization_id = organization_id
        self.settings = settings or get_settings()

    def retrieve(self, query: str, top_k: Optional[int] = None) -> List[Dict[str, Any]]:
        return retrieve(query, self.organization_id, top_k or self.settings.RAG_DEFAULT_TOP_K, self.settings)
