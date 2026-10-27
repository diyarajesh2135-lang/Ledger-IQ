"""Policy knowledge base: documents and grounded questions (organisation-scoped)."""
from datetime import datetime, timezone
from pathlib import Path
from typing import List
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status

from app.config import Settings, get_settings
from app.core.exceptions import DocumentValidationError, DuplicateDocumentError, EmptyFileError
from app.dependencies import permissions
from app.dependencies.security import get_current_user, require_admin
from app.models.rag_schemas import (
    DocumentMetadata,
    DocumentUploadResponse,
    IndexRebuildResponse,
    RAGQueryRequest,
    RAGQueryResponse,
    RAGStatusResponse,
    RetrievedChunk,
)
from app.services import knowledge_base, rag_document_store
from app.services.llm_provider import get_llm_provider
from app.services.prompt_security_service import validate_query
from app.services.rag_document_service import save_raw_document, validate_and_extract
from app.services.rag_service import RAGService
from app.services.secure_upload_service import validate_content_size, validate_filename
from app.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/rag", tags=["Policy knowledge base"])


@router.post("/documents", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED,
             summary="Upload a policy document (TXT/PDF/DOCX); it is indexed immediately")
async def upload_rag_document(
    file: UploadFile = File(..., description="TXT, PDF, or DOCX policy document"),
    request: Request = None,
    user=Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> DocumentUploadResponse:
    permissions.require(user, "policy.upload", "Your role cannot add policy documents.")
    filename = validate_filename(file.filename or "unnamed-document", request=request, settings=settings)
    content = await file.read()
    try:
        validate_content_size(content, settings, request=request)
    except EmptyFileError as exc:
        raise DocumentValidationError(str(exc)) from exc

    doc = ingest_policy_document(settings, org=user.get("organization_id"), user_email=user.get("email"), filename=filename, content=content)
    document_id = doc["document_id"]
    indexed = {"chunk_count": doc["chunk_count"]}
    return DocumentUploadResponse(
        document_id=document_id, filename=filename, status="indexed",
        chunks_indexed=int(indexed.get("chunk_count", 0)),
        message="Document added and indexed.",
    )


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None, summary="Remove a policy document")
def delete_rag_document(document_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> None:
    permissions.require(user, "policy.approve", "Only administrators and CA auditors can remove policy documents.")
    docs = {d["document_id"]: d for d in knowledge_base.organisation_documents(user.get("organization_id"), settings)}
    record = docs.get(document_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    rag_document_store.delete_metadata(document_id, settings)
    Path(record.get("raw_document_path", "")).unlink(missing_ok=True)
    knowledge_base.rebuild(settings)
    from app.audit import workspace
    workspace.delete_document_rules(settings, user.get("organization_id"), document_id)
    workspace.log_activity(settings, user.get("organization_id"), user.get("email"), "policy_document",
                           f"Removed policy document {record.get('filename')}; its rules no longer apply", "document", document_id)


@router.post("/query", response_model=RAGQueryResponse, summary="Ask a question answered from your policy documents")
def query_rag(
    request: RAGQueryRequest,
    http_request: Request,
    user=Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> RAGQueryResponse:
    question = validate_query(request.question, request=http_request, user=user)
    service = RAGService(settings=settings,
                         retrieval_service=knowledge_base.OrganisationRetriever(user.get("organization_id"), settings))
    result = service.answer(query=question, top_k=request.top_k, financial_context=request.financial_context)
    chunks = [
        RetrievedChunk(
            chunk_id=c["chunk_id"], document_id=c["document_id"],
            document_name=c.get("document_name", c["document_id"]), chunk_index=c["chunk_index"],
            page_number=c.get("page_number"), similarity_score=c["similarity_score"], text=c["text"],
        )
        for c in result.retrieved_chunks
    ]
    sources = list(dict.fromkeys(c.document_name for c in chunks))
    return RAGQueryResponse(
        question=result.question, answer=result.answer, sources=sources, retrieved_chunks=chunks,
        provider=result.provider, model=result.model, grounded=result.grounded,
        generation_status=result.generation_status, confidence_note=result.confidence_note,
    )


@router.get("/status", response_model=RAGStatusResponse, summary="Knowledge-base and AI provider status")
def rag_status(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> RAGStatusResponse:
    docs = knowledge_base.organisation_documents(user.get("organization_id"), settings)
    provider = get_llm_provider(settings)
    info = {}
    try:
        info = knowledge_base.ensure_current(settings) if docs else {}
    except Exception:
        logger.warning("Knowledge base status check failed", exc_info=True)
    return RAGStatusResponse(
        index_available=bool(docs) and bool(info),
        total_documents=len(docs),
        total_chunks=sum(int(d.get("chunk_count", 0)) for d in docs),
        embedding_model=settings.EMBEDDING_MODEL_NAME,
        embedding_backend=info.get("backend") or getattr(knowledge_base.embedder(settings), "backend", "unknown"),
        embedding_dimension=info.get("dimension"),
        llm_provider=provider.provider_name,
        llm_model=provider.model if provider.available else None,
        llm_configured=provider.available,
        indexed_documents=[DocumentMetadata(**d) for d in sorted(docs, key=lambda d: d["uploaded_at"], reverse=True)],
    )


@router.post("/index/rebuild", response_model=IndexRebuildResponse, summary="Rebuild the search index (admin)")
def rebuild_rag_index(user=Depends(require_admin), settings: Settings = Depends(get_settings)) -> IndexRebuildResponse:
    info = knowledge_base.rebuild(settings)
    return IndexRebuildResponse(
        status="rebuilt", total_documents=len(rag_document_store.list_metadata(settings)),
        total_chunks=int(info.get("vector_count", 0)), embedding_backend=info.get("backend", "unknown"),
        message="Search index rebuilt from stored documents.",
    )


def ingest_policy_document(settings: Settings, *, org: str, user_email, filename: str, content: bytes) -> dict:
    """Validate, store, index a policy document and propose its approval rules. Shared by uploads and the demo seed."""
    text, extension, page_count, checksum = validate_and_extract(content, filename, settings)
    if not text.strip():
        raise DocumentValidationError("No readable text was found in this document.", details={"filename": filename})
    existing = rag_document_store.find_by_checksum(checksum, settings, org)
    if existing is not None:
        raise DuplicateDocumentError("This document has already been uploaded.",
                                     details={"existing_document_id": existing.get("document_id")})

    document_id = uuid4().hex
    raw_path = save_raw_document(content, document_id, extension, settings)
    metadata = {
        "document_id": document_id,
        "filename": filename,
        "file_type": extension,
        "file_size_bytes": len(content),
        "checksum_sha256": checksum,
        "page_count": page_count,
        "chunk_count": 0,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "extraction_status": "extracted",
        "extracted_character_count": len(text),
        "raw_document_path": str(raw_path),
        "organization_id": org,
    }
    try:
        rag_document_store.save_metadata(metadata, settings)
        knowledge_base.rebuild(settings)
    except Exception:
        # Roll back so a document is never listed without being searchable.
        rag_document_store.delete_metadata(document_id, settings)
        raw_path.unlink(missing_ok=True)
        try:
            knowledge_base.rebuild(settings)
        except Exception:  # pragma: no cover - best effort restore
            logger.exception("Knowledge base restore after failed upload also failed")
        raise
    indexed = next((d for d in rag_document_store.list_metadata(settings) if d["document_id"] == document_id), metadata)
    from app.audit import policy_rules, workspace
    proposed = policy_rules.extract_for_document(settings, org, indexed)
    workspace.log_activity(settings, org, user_email, "policy_document",
                           f"Added policy document {filename}" + (f" — {len(proposed)} candidate rule(s) to review" if proposed else ""), "document", document_id)
    return {"document_id": document_id, "filename": filename, "chunk_count": int(indexed.get("chunk_count", 0)), "proposed": len(proposed)}
