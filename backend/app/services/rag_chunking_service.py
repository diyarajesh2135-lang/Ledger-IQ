"""Character-based chunking for extracted RAG document text.

This service deliberately stops at chunk creation. It does not create
embeddings, vector indexes, retrieval results, or LLM prompts.
"""
from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings


def chunk_document_text(
    extracted_text: str,
    document_id: str,
    settings: Optional[Settings] = None,
) -> List[Dict[str, Any]]:
    """Split extracted text into ordered, overlapping character chunks.

    ``extracted_text`` is expected to be the text returned by
    ``rag_document_service.extract_text``. Character offsets refer to the
    original string, and the end offset is exclusive.

    Empty or whitespace-only input returns an empty list. A document shorter
    than the configured chunk size produces one chunk containing all text.
    """
    if not extracted_text or not extracted_text.strip():
        return []
    if not document_id:
        raise ValueError("document_id must be a non-empty string")

    config = settings or get_settings()
    chunk_size = config.RAG_CHUNK_SIZE
    chunk_overlap = config.RAG_CHUNK_OVERLAP
    if chunk_size <= 0:
        raise ValueError("RAG_CHUNK_SIZE must be greater than zero")
    if chunk_overlap < 0:
        raise ValueError("RAG_CHUNK_OVERLAP cannot be negative")
    if chunk_overlap >= chunk_size:
        raise ValueError("RAG_CHUNK_OVERLAP must be smaller than RAG_CHUNK_SIZE")

    chunks: List[Dict[str, Any]] = []
    text_length = len(extracted_text)
    start = 0
    chunk_index = 0

    while start < text_length:
        end = min(start + chunk_size, text_length)
        if end < text_length:
            end = _snap_end(extracted_text, start, end, chunk_size)
        chunks.append(
            {
                "chunk_id": f"{document_id}_chunk_{chunk_index}",
                "document_id": document_id,
                "chunk_index": chunk_index,
                "start_char": start,
                "end_char": end,
                "text": extracted_text[start:end],
            }
        )
        chunk_index += 1
        if end == text_length:
            break
        start = _snap_start(extracted_text, max(end - chunk_overlap, start + 1), end)

    return chunks


_BREAKS = ("\n\n", "\n", ". ", "; ", "? ", "! ")


def _snap_end(text: str, start: int, end: int, chunk_size: int) -> int:
    """End a chunk at a paragraph or sentence boundary when one exists in the second half of the window."""
    floor = start + chunk_size // 2
    for sep in _BREAKS:
        i = text.rfind(sep, floor, end)
        if i != -1:
            return i + len(sep)
    return end


def _snap_start(text: str, start: int, end: int) -> int:
    """Begin the next chunk at the start of a sentence inside the overlap, so chunks don't open mid-word."""
    best = None
    for sep in _BREAKS:
        i = text.find(sep, start, end)
        if i != -1 and (best is None or i + len(sep) < best):
            best = i + len(sep)
    if best is not None and best < end:
        return best
    # The overlap sits inside one long sentence: step back to that sentence's start (never past half a chunk).
    back = max(0, end - 300)
    prev = max((text.rfind(sep, back, start) + len(sep) for sep in _BREAKS if text.rfind(sep, back, start) != -1), default=-1)
    return prev if 0 < prev < end else start


# Short alias for callers that already have extracted document text and want
# the operation name without the document-service terminology.
chunk_text = chunk_document_text
