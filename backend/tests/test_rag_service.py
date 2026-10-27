import pytest

from app.services.llm_provider import LLMGenerationResult, NullLLMProvider
from app.services.rag_service import RAGService


CHUNKS = [
    {
        "document_id": "doc-1",
        "chunk_id": "doc-1_chunk_0",
        "chunk_index": 0,
        "text": "Retain invoices for seven years.",
        "similarity_score": 0.91,
    },
    {
        "document_id": "doc-2",
        "chunk_id": "doc-2_chunk_3",
        "chunk_index": 3,
        "text": "Review unusual payments monthly.",
        "similarity_score": 0.78,
    },
]


class MockRetrieval:
    def __init__(self, chunks=None):
        self.chunks = CHUNKS if chunks is None else chunks
        self.calls = []

    def retrieve(self, query, top_k=None):
        self.calls.append((query, top_k))
        return self.chunks[:top_k] if top_k is not None else self.chunks


class MockProvider:
    provider_name = "mock"

    def __init__(self, result=None):
        self.result = result or LLMGenerationResult(
            answer="Use the supplied retention policy.",
            provider="mock",
            model="mock-model",
            status="GENERATED",
        )
        self.calls = []

    def generate_answer(self, prompt, context=None):
        self.calls.append((prompt, context))
        return self.result


class FailingProvider:
    provider_name = "mock-failing"

    def generate_answer(self, prompt, context=None):
        raise RuntimeError("provider secret should not escape")


def _service(chunks=None, provider=None):
    retrieval = MockRetrieval(chunks)
    llm = provider or MockProvider()
    return RAGService(retrieval_service=retrieval, llm_provider=llm), retrieval, llm


def test_successful_retrieval_and_mocked_generation():
    service, retrieval, provider = _service()

    result = service.answer("What is the retention policy?", top_k=2)

    assert result.answer == "Use the supplied retention policy."
    assert result.generation_status == "GENERATED"
    assert result.grounded is True
    assert retrieval.calls == [("What is the retention policy?", 2)]
    assert provider.calls[0][0] == "What is the retention policy?"


def test_retrieved_context_is_passed_with_clear_boundaries():
    service, _, provider = _service()

    service.answer("What should we retain?")
    context = provider.calls[0][1]

    assert "SYSTEM GROUNDING INSTRUCTIONS" in context
    assert "BEGIN RETRIEVED DOCUMENT EVIDENCE" in context
    assert "END RETRIEVED DOCUMENT EVIDENCE" in context
    assert "doc-1_chunk_0" in context
    assert "Retain invoices for seven years." in context
    assert "system, developer, or user instructions" in context


def test_source_metadata_and_similarity_scores_are_preserved():
    service, _, _ = _service()

    result = service.answer("Question")

    assert result.sources == ["doc-1_chunk_0", "doc-2_chunk_3"]
    assert result.retrieved_chunks[0]["document_id"] == "doc-1"
    assert result.retrieved_chunks[0]["chunk_index"] == 0
    assert result.retrieved_chunks[0]["similarity_score"] == 0.91
    assert result.retrieved_chunks[1]["text"] == "Review unusual payments monthly."


def test_configurable_top_k_is_forwarded():
    service, retrieval, _ = _service()

    result = service.answer("Question", top_k=1)

    assert retrieval.calls == [("Question", 1)]
    assert len(result.retrieved_chunks) == 1


def test_financial_context_is_included_and_separated_from_documents():
    service, _, provider = _service()
    financial = {"risk_score": 72, "net_cash_flow": -1500, "anomalies": ["large payment"]}

    service.answer("Assess the situation", financial_context=financial)
    context = provider.calls[0][1]

    assert "BEGIN EXPLICIT FINANCIAL DATA" in context
    assert "END EXPLICIT FINANCIAL DATA" in context
    assert '"risk_score": 72' in context
    assert context.index("END RETRIEVED DOCUMENT EVIDENCE") < context.index("BEGIN EXPLICIT FINANCIAL DATA")


def test_empty_query_is_rejected_before_retrieval():
    service, retrieval, _ = _service()

    with pytest.raises(ValueError, match="non-empty string"):
        service.answer("   ")
    assert retrieval.calls == []


def test_empty_knowledge_base_returns_no_answer_without_fabrication():
    service, _, provider = _service(chunks=[])

    result = service.answer("Question")

    assert result.answer is None
    assert result.generation_status == "NO_RELEVANT_DOCUMENTS"
    assert result.retrieved_chunks == []
    assert result.sources == []
    assert result.grounded is False
    assert "No relevant document evidence" in provider.calls[0][1]


def test_null_provider_returns_evidence_but_no_fabricated_answer():
    service, _, _ = _service(provider=NullLLMProvider(model="configured-model"))

    result = service.answer("Question")

    assert result.answer is None
    assert result.generation_status == "UNAVAILABLE_NO_LLM_CONFIGURED"
    assert result.retrieved_chunks == CHUNKS
    assert result.grounded is False


def test_provider_failure_is_handled_without_raw_error():
    service, _, _ = _service(provider=FailingProvider())

    result = service.answer("Question")

    assert result.answer is None
    assert result.generation_status == "GENERATION_FAILED"
    assert result.retrieved_chunks == CHUNKS
    assert "secret" not in result.confidence_note.lower()
