import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.api.routes import rag_documents
from helpers import auth_headers


class MockRAGService:
    def __init__(self, settings=None):
        self.settings = settings
        self.calls = []

    def answer(self, query, top_k=None, financial_context=None):
        self.calls.append((query, top_k, financial_context))
        return type("Result", (), {
            "question": query,
            "answer": "Mock grounded answer",
            "retrieved_chunks": [{
                "document_id": "doc-1",
                "chunk_id": "doc-1_chunk_0",
                "chunk_index": 0,
                "text": "Policy evidence",
                "similarity_score": 0.95,
            }],
            "sources": ["doc-1_chunk_0"],
            "provider": "mock",
            "model": "mock-model",
            "grounded": True,
            "generation_status": "GENERATED",
            "confidence_note": "Mock evidence",
        })()


class NullMockRAGService(MockRAGService):
    def answer(self, query, top_k=None, financial_context=None):
        result = super().answer(query, top_k, financial_context)
        result.answer = None
        result.grounded = False
        result.generation_status = "UNAVAILABLE_NO_LLM_CONFIGURED"
        return result


class FakeEmbeddingService:
    dimension = 384

    def __init__(self, settings=None):
        pass

    def embed_chunks(self, chunks):
        return [{**chunk, "embedding": [1.0] + [0.0] * 383} for chunk in chunks]


@pytest.fixture
def client(tmp_path, monkeypatch):
    settings = Settings(
        RAG_DOCUMENTS_DIR=tmp_path / "documents",
        RAG_INDEX_DIR=tmp_path / "index",
        LLM_PROVIDER=None,
        LLM_API_KEY=None,
    )
    settings.RAG_DOCUMENTS_DIR.mkdir()
    settings.RAG_INDEX_DIR.mkdir()
    app.dependency_overrides[rag_documents.get_settings] = lambda: settings
    yield TestClient(app, headers=auth_headers(settings)), settings
    app.dependency_overrides.clear()


def test_successful_document_upload(client):
    http_client, _ = client

    response = http_client.post(
        "/api/v1/rag/documents",
        files={"file": ("policy.txt", b"Keep invoices for seven years.", "text/plain")},
    )

    assert response.status_code == 201
    assert response.json()["status"] == "indexed"


def test_invalid_document_returns_structured_error(client):
    http_client, _ = client

    response = http_client.post(
        "/api/v1/rag/documents",
        files={"file": ("broken.pdf", b"not a PDF", "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["error"] == "DocumentValidationError"


def test_duplicate_document_returns_conflict(client):
    http_client, _ = client
    files = {"file": ("policy.txt", b"same document", "text/plain")}

    first = http_client.post("/api/v1/rag/documents", files=files)
    second = http_client.post("/api/v1/rag/documents", files=files)

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["error"] == "DuplicateDocumentError"


def test_query_returns_answer_sources_and_similarity_metadata(client, monkeypatch):
    http_client, _ = client
    service = MockRAGService()
    monkeypatch.setattr(rag_documents, "RAGService", lambda settings=None, **kwargs: service)

    response = http_client.post(
        "/api/v1/rag/query",
        json={"question": "What is the policy?", "top_k": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Mock grounded answer"
    assert body["generation_status"] == "GENERATED"
    assert body["sources"] == ["doc-1"]  # sources are document names (falls back to id)
    assert body["retrieved_chunks"][0]["chunk_id"] == "doc-1_chunk_0"
    assert body["retrieved_chunks"][0]["similarity_score"] == 0.95
    assert service.calls == [("What is the policy?", 1, None)]


def test_query_forwards_financial_context_and_top_k(client, monkeypatch):
    http_client, _ = client
    service = MockRAGService()
    monkeypatch.setattr(rag_documents, "RAGService", lambda settings=None, **kwargs: service)
    financial = {"risk_score": 70, "net_cash_flow": -200}

    response = http_client.post(
        "/api/v1/rag/query",
        json={"question": "Assess risk", "top_k": 3, "financial_context": financial},
    )

    assert response.status_code == 200
    assert service.calls == [("Assess risk", 3, financial)]


def test_query_without_llm_configuration_returns_unavailable_state(client, monkeypatch):
    http_client, _ = client
    monkeypatch.setattr(rag_documents, "RAGService", lambda settings=None, **kwargs: NullMockRAGService())

    response = http_client.post("/api/v1/rag/query", json={"question": "Question"})

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] is None
    assert body["generation_status"] == "UNAVAILABLE_NO_LLM_CONFIGURED"
    assert body["grounded"] is False


def test_empty_query_returns_validation_error(client):
    http_client, _ = client

    response = http_client.post("/api/v1/rag/query", json={"question": ""})

    assert response.status_code == 422


def test_status_endpoint_reports_documents_index_and_llm_state(client):
    http_client, settings = client
    upload = http_client.post(
        "/api/v1/rag/documents",
        files={"file": ("policy.txt", b"Policy content", "text/plain")},
    )
    assert upload.status_code == 201

    response = http_client.get("/api/v1/rag/status")

    assert response.status_code == 200
    body = response.json()
    assert body["total_documents"] == 1
    assert body["total_chunks"] >= 1          # indexed on upload
    assert body["index_available"] is True
    assert body["llm_configured"] is False
    assert body["embedding_backend"] == "hashing-fallback"


def test_index_rebuild_uses_stored_documents_and_creates_index(client, monkeypatch):
    http_client, settings = client
    upload = http_client.post(
        "/api/v1/rag/documents",
        files={"file": ("policy.txt", b"Policy content for indexing", "text/plain")},
    )
    assert upload.status_code == 201

    response = http_client.post("/api/v1/rag/index/rebuild")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rebuilt"
    assert body["total_documents"] == 1
    assert body["total_chunks"] >= 1
    assert (settings.RAG_INDEX_DIR / "rag_vectors.faiss").exists()
    assert (settings.RAG_INDEX_DIR / "rag_vectors_metadata.json").exists()


def test_empty_knowledge_base_query_is_returned_as_structured_response(client, monkeypatch):
    http_client, _ = client

    class EmptyService(MockRAGService):
        def answer(self, query, top_k=None, financial_context=None):
            value = super().answer(query, top_k, financial_context)
            value.answer = None
            value.retrieved_chunks = []
            value.sources = []
            value.grounded = False
            value.generation_status = "NO_RELEVANT_DOCUMENTS"
            return value

    monkeypatch.setattr(rag_documents, "RAGService", lambda settings=None, **kwargs: EmptyService())
    response = http_client.post("/api/v1/rag/query", json={"question": "Question"})

    assert response.status_code == 200
    assert response.json()["generation_status"] == "NO_RELEVANT_DOCUMENTS"
    assert response.json()["retrieved_chunks"] == []


def test_documents_and_answers_are_isolated_per_organisation(client):
    """Organisation B must never see or retrieve organisation A's policy text."""
    http_client, settings = client
    other = TestClient(app, headers=auth_headers(settings, organization_id="org-other"))
    upload = http_client.post("/api/v1/rag/documents",
                              files={"file": ("secret.txt", b"Purchases above 50,000 INR require CFO approval.", "text/plain")})
    assert upload.status_code == 201

    status_b = other.get("/api/v1/rag/status").json()
    assert status_b["total_documents"] == 0
    answer_b = other.post("/api/v1/rag/query", json={"question": "Who approves purchases above 50,000 INR?"}).json()
    assert answer_b["retrieved_chunks"] == []

    answer_a = http_client.post("/api/v1/rag/query", json={"question": "Who approves purchases above 50,000 INR?"}).json()
    assert answer_a["retrieved_chunks"] and answer_a["retrieved_chunks"][0]["document_name"] == "secret.txt"
    # Same file uploaded by another organisation is not a "duplicate" of org A's copy.
    again = other.post("/api/v1/rag/documents", files={"file": ("secret.txt", b"Purchases above 50,000 INR require CFO approval.", "text/plain")})
    assert again.status_code == 201
