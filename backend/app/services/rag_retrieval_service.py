"""Isolated query-to-FAISS retrieval service for the RAG pipeline.

This layer embeds a natural-language query with the existing Sentence
Transformer service and delegates nearest-neighbor search to the existing
persistent FAISS vector store. It does not construct prompts or call an LLM.
"""
from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings
from app.services.rag_embedding_service import RAGEmbeddingService
from app.services.rag_vector_store import RAGVectorStore


class RAGRetrievalService:
    """Generate query embeddings and retrieve matching chunk metadata."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        embedding_service: Optional[RAGEmbeddingService] = None,
        vector_store: Optional[RAGVectorStore] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.embedding_service = embedding_service or RAGEmbeddingService(settings=self.settings)
        self.vector_store = vector_store or RAGVectorStore(settings=self.settings)
        if self.embedding_service.dimension != self.vector_store.dimension:
            raise ValueError(
                "Query embedding dimension does not match the FAISS index dimension: "
                f"{self.embedding_service.dimension} != {self.vector_store.dimension}"
            )

    def retrieve(self, query: str, top_k: Optional[int] = None) -> List[Dict[str, Any]]:
        """Return the most similar chunks for a natural-language query."""
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Query must be a non-empty string")
        requested_top_k = self.settings.RAG_DEFAULT_TOP_K if top_k is None else top_k
        if not isinstance(requested_top_k, int) or isinstance(requested_top_k, bool) or requested_top_k <= 0:
            raise ValueError("top_k must be a positive integer")

        query_chunks = self.embedding_service.embed_chunks([{"text": query}])
        if len(query_chunks) != 1 or "embedding" not in query_chunks[0]:
            raise RuntimeError("Query embedding service did not return exactly one embedding")
        embedding = query_chunks[0]["embedding"]
        if len(embedding) != self.vector_store.dimension:
            raise ValueError(
                "Query embedding dimension does not match the FAISS index dimension: "
                f"{len(embedding)} != {self.vector_store.dimension}"
            )

        matches = self.vector_store.search(embedding, top_k=requested_top_k)
        return [
            {
                "document_id": match["document_id"],
                "chunk_id": match["chunk_id"],
                "chunk_index": match["chunk_index"],
                "text": match["text"],
                "similarity_score": float(match["similarity_score"]),
            }
            for match in matches
        ]


def retrieve_chunks(
    query: str,
    top_k: Optional[int] = None,
    settings: Optional[Settings] = None,
) -> List[Dict[str, Any]]:
    """Convenience function using the configured embedding service and index."""
    return RAGRetrievalService(settings=settings).retrieve(query, top_k=top_k)
