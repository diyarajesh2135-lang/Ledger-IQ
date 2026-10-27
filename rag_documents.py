"""RAG API endpoints for documents, querying, status, and index rebuild."""
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, UploadFile, status

from app.config import Settings, get_settings
from app.dependencies.security import get_optional_user
from app.core.exceptions import DocumentValidationError, DuplicateDocumentError
from app.models.rag_schemas import (
    DocumentMetadata,
    DocumentUploadResponse,
    IndexRebuildResponse,
    RAGQueryRequest,
    RAGQueryResponse,
    RAGStatusResponse,
    RetrievedChunk,
)
from app.services import rag_document_store
from app.services.rag_chunking_service import chunk_document_text
from app.services.rag_document_service import extract_text, save_raw_document, validate_and_extract
from app.services.rag_embedding_service import RAGEmbeddingService
from app.services.rag_service import RAGService
from app.services.prompt_security_service import validate_query
from app.services.rag_vector_store import RAGVectorStore
from app.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/rag", tags=["RAG"])


@router.post(
    "/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a RAG knowledge document (TXT/PDF/DOCX)",
)
async def upload_rag_document(
    file: UploadFile = File(..., description="TXT, PDF, or DOCX knowledge document"),
    settings: Settings = Depends(get_settings),
) -> DocumentUploadResponse:
    filename = file.filename or "unnamed-document"
    content = await file.read()
    logger.info("Received RAG document upload: filename='%s', size=%d bytes", filename, len(content))

    text, extension, page_count, checksum = validate_and_extract(content, filename, settings)
    existing = rag_document_store.find_by_checksum(checksum, settings)
    if existing is not None:
        raise DuplicateDocumentError(
            "This document has already been uploaded.",
            details={
                "checksum_sha256": checksum,
                "existing_document_id": existing.get("document_id"),
            },
        )

    document_id = uuid4().hex
    raw_path = save_raw_document(content, document_id, extension, settings)
    uploaded_at = datetime.now(timezone.utc)
    metadata = {
        "document_id": document_id,
        "filename": filename,
        "file_type": extension,
        "file_size_bytes": len(content),
        "checksum_sha256": checksum,
        "page_count": page_count,
        "chunk_count": 0,
        "uploaded_at": uploaded_at.isoformat(),
        "extraction_status": "extracted",
        "extracted_character_count": len(text),
        "raw_document_path": str(raw_path),
    }
    try:
        rag_document_store.save_metadata(metadata, settings)
    except Exception:
        raw_path.unlink(missing_ok=True)
        raise

    return DocumentUploadResponse(
        document_id=document_id,
        filename=filename,
        status="uploaded",
        chunks_indexed=0,
        message="Document validated, text extracted, and metadata persisted. Run index rebuild to make it searchable.",
    )


@router.post(
    "/query",
    response_model=RAGQueryResponse,
    summary="Query the grounded RAG knowledge base",
)
def query_rag(
    request: RAGQueryRequest,
    settings: Settings = Depends(get_settings),
    user=Depends(get_optional_user),
) -> RAGQueryResponse:
    question = validate_query(request.question, user=user, settings=settings)
    result = RAGService(settings=settings).answer(
        query=question,
        top_k=request.top_k,
        financial_context=request.financial_context,
    )
    retrieved_chunks = [
        RetrievedChunk(
            chunk_id=chunk["chunk_id"],
            document_id=chunk["document_id"],
            document_name=chunk.get("document_name", chunk["document_id"]),
            chunk_index=chunk["chunk_index"],
            page_number=chunk.get("page_number"),
            similarity_score=chunk["similarity_score"],
            text=chunk["text"],
        )
        for chunk in result.retrieved_chunks
    ]
    return RAGQueryResponse(
        question=result.question,
        answer=result.answer,
        sources=result.sources,
        retrieved_chunks=retrieved_chunks,
        provider=result.provider,
        model=result.model,
        grounded=result.grounded,
        generation_status=result.generation_status,
        confidence_note=result.confidence_note,
    )


@router.get(
    "/status",
    response_model=RAGStatusResponse,
    summary="Get RAG knowledge-base and provider status",
)
def rag_status(settings: Settings = Depends(get_settings)) -> RAGStatusResponse:
    records = rag_document_store.list_metadata(settings)
    index_available = False
    total_chunks = 0
    embedding_dimension = None
    if (Path(settings.RAG_INDEX_DIR) / "rag_vectors.faiss").exists() and (
        Path(settings.RAG_INDEX_DIR) / "rag_vectors_metadata.json"
    ).exists():
        try:
            store = RAGVectorStore(settings=settings)
            index_available = True
            total_chunks = store.vector_count
            embedding_dimension = store.dimension
        except (OSError, ValueError, RuntimeError):
            logger.warning("RAG index files exist but could not be loaded", exc_info=True)

    indexed_documents = [DocumentMetadata(**record) for record in records]
    provider = (settings.LLM_PROVIDER or "none").strip().lower() or "none"
    return RAGStatusResponse(
        index_available=index_available,
        total_documents=len(records),
        total_chunks=total_chunks,
        embedding_model=settings.EMBEDDING_MODEL_NAME,
        embedding_backend="sentence-transformers",
        embedding_dimension=embedding_dimension,
        llm_provider=provider,
        llm_model=settings.LLM_MODEL,
        llm_configured=bool(settings.LLM_PROVIDER and settings.LLM_API_KEY),
        indexed_documents=indexed_documents,
    )


@router.post(
    "/index/rebuild",
    response_model=IndexRebuildResponse,
    summary="Rebuild the FAISS RAG index from stored documents",
)
def rebuild_rag_index(settings: Settings = Depends(get_settings)) -> IndexRebuildResponse:
    records = rag_document_store.list_metadata(settings)
    embedding_service = RAGEmbeddingService(settings=settings)
    vector_store = RAGVectorStore(
        settings=settings,
        dimension=embedding_service.dimension,
        auto_load=False,
    )

    for record in records:
        raw_path = Path(record.get("raw_document_path", ""))
        if not raw_path.exists():
            raise DocumentValidationError(
                f"Stored document '{record.get('filename', record.get('document_id'))}' is missing.",
                details={"document_id": record.get("document_id")},
            )
        content = raw_path.read_bytes()
        extension = record.get("file_type", Path(record["filename"]).suffix.lower())
        extracted_text, _ = extract_text(content, record["filename"], extension)
        chunks = chunk_document_text(extracted_text, record["document_id"], settings)
        vector_store.add_embeddings(embedding_service.embed_chunks(chunks))

    vector_store.save()
    return IndexRebuildResponse(
        status="rebuilt",
        total_documents=len(records),
        total_chunks=vector_store.vector_count,
        embedding_backend="sentence-transformers",
        message="FAISS index rebuilt from stored RAG documents.",
    )
