"""Persistent FAISS vector storage for metadata-preserving RAG embeddings.

This service owns only vector indexing and position-to-chunk metadata mapping.
It does not implement document ingestion, chunking, embedding generation,
retrieval orchestration, or LLM functionality.
"""
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from app.config import Settings, get_settings


DEFAULT_EMBEDDING_DIMENSION = 384
INDEX_FILENAME = "rag_vectors.faiss"
METADATA_FILENAME = "rag_vectors_metadata.json"


class RAGVectorStore:
    """FAISS inner-product index with cosine-normalized vectors."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        dimension: int = DEFAULT_EMBEDDING_DIMENSION,
        auto_load: bool = True,
    ) -> None:
        if dimension <= 0:
            raise ValueError("Vector dimension must be greater than zero")
        self.settings = settings or get_settings()
        self.dimension = int(dimension)
        self.index_path = Path(self.settings.RAG_INDEX_DIR) / INDEX_FILENAME
        self.metadata_path = Path(self.settings.RAG_INDEX_DIR) / METADATA_FILENAME
        self._metadata: List[Dict[str, Any]] = []

        import faiss

        self._faiss = faiss
        self.index = faiss.IndexFlatIP(self.dimension)
        if auto_load and self.index_path.exists() and self.metadata_path.exists():
            self.load()

    @property
    def vector_count(self) -> int:
        return int(self.index.ntotal)

    @property
    def metadata(self) -> List[Dict[str, Any]]:
        return list(self._metadata)

    def _validate_matrix(self, embeddings: Sequence[Sequence[float]]) -> np.ndarray:
        matrix = np.asarray(embeddings, dtype=np.float32)
        if matrix.size == 0:
            return np.empty((0, self.dimension), dtype=np.float32)
        if matrix.ndim != 2 or matrix.shape[1] != self.dimension:
            actual = matrix.shape[1] if matrix.ndim == 2 else None
            raise ValueError(
                f"Embedding dimension mismatch: expected {self.dimension}, got {actual}"
            )
        if not np.isfinite(matrix).all():
            raise ValueError("Embeddings must contain only finite numeric values")
        norms = np.linalg.norm(matrix, axis=1)
        if np.any(norms == 0):
            raise ValueError("Embeddings must not contain zero vectors")
        self._faiss.normalize_L2(matrix)
        return matrix

    def add_embeddings(self, embedded_chunks: List[Dict[str, Any]]) -> int:
        """Add embedded chunks and return the number of vectors added."""
        if not embedded_chunks:
            return 0
        vectors = [chunk.get("embedding") for chunk in embedded_chunks]
        matrix = self._validate_matrix(vectors)
        metadata = [{key: value for key, value in chunk.items() if key != "embedding"}
                    for chunk in embedded_chunks]
        self.index.add(matrix)
        self._metadata.extend(metadata)
        return len(embedded_chunks)

    def save(self) -> None:
        """Persist the FAISS index and position-aligned chunk metadata."""
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        if self.vector_count != len(self._metadata):
            raise RuntimeError("FAISS index and metadata mapping are out of sync")
        self._faiss.write_index(self.index, str(self.index_path))
        self.metadata_path.write_text(
            json.dumps(self._metadata, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def load(self) -> None:
        """Load the persisted FAISS index and metadata mapping."""
        if not self.index_path.exists() or not self.metadata_path.exists():
            raise FileNotFoundError("Persisted FAISS index or metadata mapping was not found")
        loaded = self._faiss.read_index(str(self.index_path))
        if loaded.d != self.dimension:
            raise ValueError(
                f"Persisted index dimension mismatch: expected {self.dimension}, got {loaded.d}"
            )
        metadata = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        if not isinstance(metadata, list) or len(metadata) != loaded.ntotal:
            raise ValueError("Persisted metadata mapping does not match FAISS vector count")
        self.index = loaded
        self._metadata = metadata

    def search(self, embedding: Sequence[float], top_k: int = 5) -> List[Dict[str, Any]]:
        """Return matching chunk metadata with cosine similarity scores."""
        if top_k <= 0:
            return []
        matrix = self._validate_matrix([embedding])
        if self.vector_count == 0:
            return []
        scores, positions = self.index.search(matrix, min(top_k, self.vector_count))
        results: List[Dict[str, Any]] = []
        for score, position in zip(scores[0], positions[0]):
            if position < 0:
                continue
            results.append({
                **self._metadata[int(position)],
                "similarity_score": float(score),
            })
        return results
