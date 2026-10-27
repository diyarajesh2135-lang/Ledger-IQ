from app.config import Settings
from app.services.rag_chunking_service import chunk_document_text


def _settings(chunk_size=10, overlap=3):
    return Settings(RAG_CHUNK_SIZE=chunk_size, RAG_CHUNK_OVERLAP=overlap)


def test_chunks_respect_configured_size_and_overlap():
    text = "0123456789ABCDEFGHIJ"
    chunks = chunk_document_text(text, "doc-1", _settings(chunk_size=10, overlap=3))

    assert [chunk["text"] for chunk in chunks] == [
        "0123456789",
        "789ABCDEFG",
        "EFGHIJ",
    ]
    assert all(len(chunk["text"]) <= 10 for chunk in chunks)
    assert chunks[0]["text"][-3:] == chunks[1]["text"][:3]
    assert chunks[1]["text"][-3:] == chunks[2]["text"][:3]


def test_chunks_are_ordered_and_preserve_document_metadata():
    chunks = chunk_document_text("abcdefghij", "invoice-42", _settings(4, 1))

    assert [chunk["chunk_index"] for chunk in chunks] == list(range(len(chunks)))
    assert [chunk["start_char"] for chunk in chunks] == [0, 3, 6]
    assert [chunk["end_char"] for chunk in chunks] == [4, 7, 10]
    assert all(chunk["document_id"] == "invoice-42" for chunk in chunks)
    assert [chunk["chunk_id"] for chunk in chunks] == [
        "invoice-42_chunk_0",
        "invoice-42_chunk_1",
        "invoice-42_chunk_2",
    ]


def test_short_document_returns_one_complete_chunk():
    text = "short document"
    chunks = chunk_document_text(text, "short", _settings(chunk_size=100, overlap=10))

    assert len(chunks) == 1
    assert chunks[0]["text"] == text
    assert chunks[0]["start_char"] == 0
    assert chunks[0]["end_char"] == len(text)


def test_empty_and_whitespace_only_input_returns_no_chunks():
    assert chunk_document_text("", "empty", _settings()) == []
    assert chunk_document_text("   \n\t", "blank", _settings()) == []
