"""Filesystem-backed metadata storage for uploaded RAG documents.

This module intentionally stores document metadata only. Chunking, embeddings,
vector indexes, and retrieval belong to later RAG tasks.
"""
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import Settings
from app.core.exceptions import DuplicateDocumentError


METADATA_DIRNAME = "metadata"


def _metadata_dir(settings: Settings) -> Path:
    path = settings.RAG_INDEX_DIR / METADATA_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def _metadata_path(document_id: str, settings: Settings) -> Path:
    return _metadata_dir(settings) / f"{document_id}.json"


def find_by_checksum(checksum_sha256: str, settings: Settings, organization_id: Any = ...) -> Optional[Dict[str, Any]]:
    for path in _metadata_dir(settings).glob("*.json"):
        try:
            metadata = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if metadata.get("checksum_sha256") != checksum_sha256:
            continue
        # Duplicate detection is per organisation; `...` means "any organisation".
        if organization_id is ... or metadata.get("organization_id") == organization_id:
            return metadata
    return None


def save_metadata(metadata: Dict[str, Any], settings: Settings) -> Dict[str, Any]:
    existing = find_by_checksum(metadata["checksum_sha256"], settings, metadata.get("organization_id", ...))
    if existing is not None and existing.get("document_id") == metadata.get("document_id"):
        existing = None  # updating the same record
    if existing is not None:
        raise DuplicateDocumentError(
            "This document has already been uploaded.",
            details={
                "checksum_sha256": metadata["checksum_sha256"],
                "existing_document_id": existing.get("document_id"),
            },
        )
    path = _metadata_path(metadata["document_id"], settings)
    path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    return metadata


def list_metadata(settings: Settings) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for path in sorted(_metadata_dir(settings).glob("*.json")):
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return records


def delete_metadata(document_id: str, settings: Settings) -> Optional[Dict[str, Any]]:
    path = _metadata_path(document_id, settings)
    if not path.exists():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    path.unlink()
    return record
