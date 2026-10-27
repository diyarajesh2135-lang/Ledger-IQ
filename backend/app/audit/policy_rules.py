"""Candidate approval rules extracted from policy documents.

Extraction is deterministic (see rules.extract_policy_bands): a sentence must
contain a requirement verb, an approval/evidence noun and a money amount. Every
candidate is stored as *proposed* with the exact source sentence; only rules a
person approves are used by audits. Editing a rule creates a new version and
supersedes the old one, so the history of what was applied stays traceable.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List

from app.audit import rules, workspace
from app.audit.store import now
from app.config import Settings
from app.services.rag_document_service import extract_text

_REQ = re.compile(r"\b(require[sd]?|must|should|needs?)\b.*", re.I)


def document_text(document: Dict[str, Any]) -> str:
    path = Path(document.get("raw_document_path", ""))
    if not path.exists():
        return ""
    text, _ = extract_text(path.read_bytes(), document["filename"], document.get("file_type") or path.suffix)
    return text


def requirement_of(sentence: str) -> str:
    match = _REQ.search(sentence)
    text = match.group(0) if match else sentence
    return text[:200].rstrip(" .") + ("…" if len(text) > 200 else "")


def extract_for_document(settings: Settings, organization_id: str, document: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Insert proposed rules for a document (idempotent: existing candidates are kept as they are)."""
    text = document_text(document)
    sentences = [" ".join(s.split()) for s in re.split(r"(?<=[.;!?])\s+|\n+", text or "")]
    bands = rules.extract_policy_bands([(document["document_id"], document["filename"], text)])
    rows = []
    for band in bands:
        index = next((i for i, s in enumerate(sentences) if s == band.sentence), None)
        rows.append({
            "rule_id": band.proposal_id, "organization_id": organization_id, "document_id": band.document_id, "document_name": band.document_name,
            "kind": "approval_band", "lower_amount": band.lower, "upper_amount": band.upper, "requirement": requirement_of(band.sentence),
            "source_text": band.sentence, "source_index": index, "status": "proposed", "version": 1, "created_at": now(),
        })
    workspace.insert_policy_rules(settings, rows)
    return workspace.list_policy_rules(settings, organization_id, document["document_id"])
