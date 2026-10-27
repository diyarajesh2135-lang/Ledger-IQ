import json

import numpy as np
import pytest

from app.config import Settings
from app.services.rag_vector_store import (
    INDEX_FILENAME,
    METADATA_FILENAME,
    RAGVectorStore,
)


DIMENSION = 384


def _settings(tmp_path):
    return Settings(RAG_INDEX_DIR=tmp_path / "rag-index")


def _vector(axis):
    values = np.zeros(DIMENSION, dtype=np.float32)
    values[axis] = 1.0
    return values.tolist()


def _chunk(chunk_id, index, text, vector):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc-1",
        "chunk_index": index,
        "start_char": index * 10,
        "end_char": index * 10 + len(text),
        "text": text,
        "embedding": vector,
    }


def test_index_creation_and_dimension(tmp_path):
    store = RAGVectorStore(settings=_settings(tmp_path))

    assert store.dimension == DIMENSION
    assert store.index.d == DIMENSION
    assert store.vector_count == 0


def test_adding_vectors_and_vector_count(tmp_path):
    store = RAGVectorStore(settings=_settings(tmp_path))
    chunks = [_chunk("c0", 0, "first", _vector(0)), _chunk("c1", 1, "second", _vector(1))]

    added = store.add_embeddings(chunks)

    assert added == 2
    assert store.vector_count == 2
    assert len(store.metadata) == 2


def test_similarity_search_returns_scores_and_correct_metadata(tmp_path):
    store = RAGVectorStore(settings=_settings(tmp_path))
    store.add_embeddings([
        _chunk("c0", 0, "first", _vector(0)),
        _chunk("c1", 1, "second", _vector(1)),
    ])

    results = store.search(_vector(1), top_k=2)

    assert len(results) == 2
    assert results[0]["chunk_id"] == "c1"
    assert results[0]["chunk_index"] == 1
    assert results[0]["start_char"] == 10
    assert results[0]["end_char"] == 16
    assert results[0]["text"] == "second"
    assert results[0]["similarity_score"] == pytest.approx(1.0)
    assert results[1]["chunk_id"] == "c0"


def test_persistence_to_disk_writes_index_and_metadata(tmp_path):
    settings = _settings(tmp_path)
    store = RAGVectorStore(settings=settings)
    store.add_embeddings([_chunk("c0", 0, "first", _vector(0))])

    store.save()

    assert (settings.RAG_INDEX_DIR / INDEX_FILENAME).exists()
    assert (settings.RAG_INDEX_DIR / METADATA_FILENAME).exists()
    assert json.loads((settings.RAG_INDEX_DIR / METADATA_FILENAME).read_text())[0]["chunk_id"] == "c0"


def test_reloading_persisted_index_restores_vectors_and_mapping(tmp_path):
    settings = _settings(tmp_path)
    original = RAGVectorStore(settings=settings)
    original.add_embeddings([_chunk("c0", 0, "first", _vector(0))])
    original.save()

    reloaded = RAGVectorStore(settings=settings)
    results = reloaded.search(_vector(0), top_k=1)

    assert reloaded.vector_count == 1
    assert reloaded.metadata[0]["chunk_id"] == "c0"
    assert results[0]["document_id"] == "doc-1"
    assert results[0]["similarity_score"] == pytest.approx(1.0)


def test_dimension_mismatch_is_rejected_on_add_and_search(tmp_path):
    store = RAGVectorStore(settings=_settings(tmp_path))

    with pytest.raises(ValueError, match="dimension mismatch"):
        store.add_embeddings([_chunk("bad", 0, "bad", [1.0, 2.0])])
    with pytest.raises(ValueError, match="dimension mismatch"):
        store.search([1.0, 2.0], top_k=1)


def test_empty_input_and_empty_index_are_safe(tmp_path):
    store = RAGVectorStore(settings=_settings(tmp_path))

    assert store.add_embeddings([]) == 0
    assert store.search(_vector(0), top_k=5) == []


def test_empty_search_parameters_are_safe(tmp_path):
    store = RAGVectorStore(settings=_settings(tmp_path))
    store.add_embeddings([_chunk("c0", 0, "first", _vector(0))])

    assert store.search(_vector(0), top_k=0) == []
