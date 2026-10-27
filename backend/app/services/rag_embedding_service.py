"""Sentence Transformers embedding service for RAG chunks.

This service creates one dense embedding per chunk and carries the original
chunk metadata alongside the vector. It intentionally does not implement
FAISS, vector storage, retrieval, or LLM functionality.
"""
from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings


class HashingEmbeddingModel:
    """Deterministic lexical embeddings used when no neural model is available."""

    backend_name = "hashing-fallback"

    def __init__(self, dimension: int = 384) -> None:
        from sklearn.feature_extraction.text import HashingVectorizer

        self._dimension = dimension
        self._vectorizer = HashingVectorizer(
            n_features=dimension, ngram_range=(1, 2), alternate_sign=False,
            norm="l2", lowercase=True, stop_words="english",
        )

    def get_sentence_embedding_dimension(self) -> int:
        return self._dimension

    def encode(self, texts, convert_to_numpy=True, show_progress_bar=False):
        import numpy as np

        matrix = self._vectorizer.transform(list(texts)).toarray().astype("float32")
        # Avoid zero vectors (e.g. a query of only stop-words): add a tiny constant.
        empty = ~matrix.any(axis=1)
        if empty.any():
            matrix[empty] = 1.0 / np.sqrt(self._dimension)
        return matrix


class RAGEmbeddingService:
    """Load the configured Sentence Transformer and embed chunk objects."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        model: Any = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.model_name = self.settings.EMBEDDING_MODEL_NAME
        # Injection is only for deterministic unit tests; production use
        # always constructs SentenceTransformer with the configured model.
        self.backend = "sentence-transformers"
        if model is None and getattr(self.settings, "RAG_EMBEDDING_BACKEND", "auto") == "hashing":
            self.model = HashingEmbeddingModel()
            self.backend = HashingEmbeddingModel.backend_name
        elif model is None:
            try:
                from sentence_transformers import SentenceTransformer
                self.model = SentenceTransformer(self.model_name)
            except Exception as exc:  # ImportError, or model download failure offline
                if not getattr(self.settings, "RAG_ALLOW_HASHING_FALLBACK", True):
                    raise RuntimeError(
                        "Sentence Transformers is required for RAG embeddings. "
                        "Install the declared sentence-transformers dependency."
                    ) from exc
                # Offline fallback: lexical hashing embeddings (no model download,
                # deterministic). Retrieval quality is lower than the neural model
                # and is reported as such in the knowledge-base status.
                self.model = HashingEmbeddingModel()
                self.backend = HashingEmbeddingModel.backend_name
        else:
            self.model = model
        self.embedding_dimension = int(self.model.get_sentence_embedding_dimension())

    @property
    def dimension(self) -> int:
        """Return the configured model's output vector dimension."""
        return self.embedding_dimension

    def embed_chunks(self, chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Return one metadata-preserving embedding record per input chunk."""
        if not chunks:
            return []
        texts = [str(chunk.get("text", "")) for chunk in chunks]
        vectors = self.model.encode(
            texts,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        if len(vectors) != len(chunks):
            raise RuntimeError(
                "Sentence Transformer returned a different number of vectors "
                "than input chunks."
            )

        embedded: List[Dict[str, Any]] = []
        for chunk, vector in zip(chunks, vectors):
            values = vector.tolist()
            if len(values) != self.embedding_dimension:
                raise RuntimeError(
                    "Sentence Transformer returned an unexpected embedding dimension."
                )
            embedded.append({**chunk, "embedding": values})
        return embedded


def embed_chunks(
    chunks: List[Dict[str, Any]],
    settings: Optional[Settings] = None,
) -> List[Dict[str, Any]]:
    """Convenience function using a newly initialized configured service."""
    return RAGEmbeddingService(settings=settings).embed_chunks(chunks)
