import sys
import types

import numpy as np

from app.config import Settings
from app.services.rag_embedding_service import RAGEmbeddingService


class FakeSentenceTransformer:
    instances = []

    def __init__(self, model_name):
        self.model_name = model_name
        self.encode_calls = []
        self.instances.append(self)

    def get_sentence_embedding_dimension(self):
        return 4

    def encode(self, texts, convert_to_numpy, show_progress_bar):
        self.encode_calls.append((texts, convert_to_numpy, show_progress_bar))
        return np.asarray([[float(len(text)), 1.0, 2.0, 3.0] for text in texts])


def _settings():
    return Settings(EMBEDDING_MODEL_NAME="sentence-transformers/all-MiniLM-L6-v2", RAG_EMBEDDING_BACKEND="auto")


def _chunks():
    return [
        {
            "chunk_id": "doc-1_chunk_0",
            "document_id": "doc-1",
            "chunk_index": 0,
            "start_char": 0,
            "end_char": 5,
            "text": "hello",
        },
        {
            "chunk_id": "doc-1_chunk_1",
            "document_id": "doc-1",
            "chunk_index": 1,
            "start_char": 5,
            "end_char": 10,
            "text": "world",
        },
    ]


def test_model_initialization_uses_configured_sentence_transformer(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        types.SimpleNamespace(SentenceTransformer=FakeSentenceTransformer),
    )
    FakeSentenceTransformer.instances.clear()

    service = RAGEmbeddingService(settings=_settings())

    assert service.model_name == "sentence-transformers/all-MiniLM-L6-v2"
    assert FakeSentenceTransformer.instances[0].model_name == service.model_name
    assert service.dimension == 4


def test_embedding_generation_preserves_chunk_metadata_and_adds_vector():
    service = RAGEmbeddingService(settings=_settings(), model=FakeSentenceTransformer("test"))

    embedded = service.embed_chunks(_chunks())

    assert len(embedded) == 2
    assert embedded[0]["chunk_id"] == "doc-1_chunk_0"
    assert embedded[0]["document_id"] == "doc-1"
    assert embedded[0]["chunk_index"] == 0
    assert embedded[0]["start_char"] == 0
    assert embedded[0]["end_char"] == 5
    assert embedded[0]["text"] == "hello"
    assert embedded[0]["embedding"] == [5.0, 1.0, 2.0, 3.0]


def test_number_of_vectors_matches_number_of_chunks():
    service = RAGEmbeddingService(settings=_settings(), model=FakeSentenceTransformer("test"))

    embedded = service.embed_chunks(_chunks())

    assert len(embedded) == len(_chunks())
    assert all("embedding" in item for item in embedded)


def test_all_embeddings_have_consistent_configured_dimension():
    service = RAGEmbeddingService(settings=_settings(), model=FakeSentenceTransformer("test"))

    embedded = service.embed_chunks(_chunks())

    assert service.dimension == 4
    assert {len(item["embedding"]) for item in embedded} == {service.dimension}


def test_empty_input_returns_empty_without_encoding():
    model = FakeSentenceTransformer("test")
    service = RAGEmbeddingService(settings=_settings(), model=model)

    assert service.embed_chunks([]) == []
    assert model.encode_calls == []
