import numpy as np
import pytest

from app.config import Settings
from app.services.rag_retrieval_service import RAGRetrievalService
from app.services.rag_vector_store import RAGVectorStore


DIMENSION = 384


class StubEmbeddingService:
    dimension = DIMENSION

    def __init__(self):
        self.queries = []

    def embed_chunks(self, chunks):
        self.queries.extend(chunk["text"] for chunk in chunks)
        vectors = []
        for chunk in chunks:
            vector = np.zeros(DIMENSION, dtype=np.float32)
            vector[0 if chunk["text"] == "revenue query" else 1] = 1.0
            vectors.append({**chunk, "embedding": vector.tolist()})
        return vectors


def _settings(tmp_path, top_k=5):
    return Settings(RAG_INDEX_DIR=tmp_path / "rag-index", RAG_DEFAULT_TOP_K=top_k)


def _vector(axis, magnitude=1.0):
    vector = np.zeros(DIMENSION, dtype=np.float32)
    vector[axis] = magnitude
    return vector.tolist()


def _mixed_vector(first_axis, second_axis):
    vector = np.zeros(DIMENSION, dtype=np.float32)
    vector[first_axis] = 1.0
    vector[second_axis] = 1.0
    return vector.tolist()


def _chunk(chunk_id, index, text, embedding):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc-1",
        "chunk_index": index,
        "start_char": index * 10,
        "end_char": index * 10 + len(text),
        "text": text,
        "embedding": embedding,
    }


def _service(tmp_path, top_k=5, populate=True):
    settings = _settings(tmp_path, top_k=top_k)
    store = RAGVectorStore(settings=settings)
    if populate:
        store.add_embeddings([
            _chunk("c0", 0, "revenue policy", _vector(0)),
            _chunk("c1", 1, "expense policy", _vector(1)),
            _chunk("c2", 2, "mixed policy", _mixed_vector(0, 2)),
        ])
    embedder = StubEmbeddingService()
    return RAGRetrievalService(
        settings=settings,
        embedding_service=embedder,
        vector_store=store,
    ), embedder


def test_query_embedding_is_generated_from_the_user_query(tmp_path):
    service, embedder = _service(tmp_path)

    service.retrieve("revenue query")

    assert embedder.queries == ["revenue query"]


def test_top_k_retrieval_and_similarity_ordering(tmp_path):
    service, _ = _service(tmp_path)

    results = service.retrieve("revenue query", top_k=2)

    assert len(results) == 2
    assert [result["chunk_id"] for result in results] == ["c0", "c2"]
    assert results[0]["similarity_score"] >= results[1]["similarity_score"]
    assert results[0]["similarity_score"] == pytest.approx(1.0)


def test_correct_chunk_metadata_is_returned(tmp_path):
    service, _ = _service(tmp_path)

    result = service.retrieve("revenue query", top_k=1)[0]

    assert result == {
        "document_id": "doc-1",
        "chunk_id": "c0",
        "chunk_index": 0,
        "text": "revenue policy",
        "similarity_score": pytest.approx(1.0),
    }


def test_configured_default_top_k_is_used(tmp_path):
    service, _ = _service(tmp_path, top_k=1)

    assert len(service.retrieve("revenue query")) == 1


def test_explicit_top_k_overrides_configuration(tmp_path):
    service, _ = _service(tmp_path, top_k=1)

    assert len(service.retrieve("revenue query", top_k=3)) == 3


def test_empty_knowledge_base_returns_empty_results(tmp_path):
    service, embedder = _service(tmp_path, populate=False)

    assert service.retrieve("revenue query") == []
    assert embedder.queries == ["revenue query"]


def test_empty_or_invalid_query_is_rejected(tmp_path):
    service, _ = _service(tmp_path)

    with pytest.raises(ValueError, match="non-empty string"):
        service.retrieve("")
    with pytest.raises(ValueError, match="non-empty string"):
        service.retrieve("   ")
    with pytest.raises(ValueError, match="non-empty string"):
        service.retrieve(None)
    with pytest.raises(ValueError, match="positive integer"):
        service.retrieve("revenue query", top_k=0)


def test_query_embedding_dimension_must_match_faiss_index(tmp_path):
    settings = _settings(tmp_path)
    store = RAGVectorStore(settings=settings, dimension=3)
    embedder = StubEmbeddingService()

    with pytest.raises(ValueError, match="dimension"):
        RAGRetrievalService(
            settings=settings,
            embedding_service=embedder,
            vector_store=store,
        )
