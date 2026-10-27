"""Resolve reconciliation candidates against LedgerIQ's stored transaction dataset.

This application currently has no bank-statement-specific or ledger/journal
repository. A stored uploaded transaction row can establish only that the
candidate exists in the selected LedgerIQ dataset; it cannot establish bank or
ledger support, payment ownership, or settlement. Those states remain UNKNOWN.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from fastapi import Request

from app.config import Settings
from app.dependencies.security import enforce_organization
from app.models.invoice_schemas import EvidenceState, InvoiceReconciliationRequest, ReconciliationEvidence
from app.services import dataset_store


_SOURCE_FIELDS = (
    "transaction_date",
    "description",
    "amount",
    "transaction_type",
    "reference_number",
    "currency",
)


def _clean_value(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _row_id(value: Any) -> Optional[int]:
    try:
        number = float(value)
        return int(number) if math.isfinite(number) and number.is_integer() else None
    except (TypeError, ValueError, OverflowError):
        return None


def _reference(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _same_field(field: str, supplied: Any, stored: Any) -> bool:
    supplied, stored = _clean_value(supplied), _clean_value(stored)
    if field == "amount":
        try:
            return math.isclose(float(supplied), float(stored), rel_tol=0.0, abs_tol=1e-9)
        except (TypeError, ValueError, OverflowError):
            return supplied == stored
    if field == "transaction_date":
        return str(supplied or "")[:10] == str(stored or "")[:10]
    if field == "reference_number":
        return _reference(supplied) == _reference(stored)
    return str(supplied or "").strip().casefold() == str(stored or "").strip().casefold()


def resolve_reconciliation_candidates(
    request: InvoiceReconciliationRequest,
    settings: Settings,
    user: Optional[dict] = None,
    http_request: Optional[Request] = None,
) -> Tuple[List[Dict[str, Any]], ReconciliationEvidence]:
    """Return canonical candidate rows and server-derived evidence states.

    Legacy payloads still accept their inline candidate list, but every source
    state remains UNKNOWN because those rows cannot be tied to stored records.
    If ``source_dataset_id`` is supplied, all candidates are reloaded from that
    dataset and optional row IDs only select records; caller row values are
    never used as source truth. Caller-provided bank/ledger PRESENT states are
    deliberately ignored because this application has no source repositories
    with which to verify them.
    """
    unknown = ReconciliationEvidence(
        transaction_candidate=EvidenceState.UNKNOWN,
        bank=EvidenceState.UNKNOWN,
        ledger=EvidenceState.UNKNOWN,
    )
    if not request.source_dataset_id:
        return list(request.transactions), unknown

    meta = dataset_store.load_dataset_meta(request.source_dataset_id, settings)
    if user:
        enforce_organization(meta.get("organization_id"), user, http_request)
    frame = dataset_store.load_dataset_df(request.source_dataset_id, settings)
    if "row_id" not in frame.columns:
        return [], unknown

    rows_by_id: Dict[int, Dict[str, Any]] = {}
    for raw in frame.to_dict(orient="records"):
        rid = _row_id(raw.get("row_id"))
        if rid is None or rid in rows_by_id:
            continue
        cleaned = {key: _clean_value(value) for key, value in raw.items()}
        cleaned["row_id"] = rid
        rows_by_id[rid] = cleaned

    requested_ids = list(request.candidate_row_ids)
    if not requested_ids:
        requested_ids = [rid for item in request.transactions if (rid := _row_id(item.get("row_id"))) is not None]
    requested_ids = list(dict.fromkeys(requested_ids))
    selected_ids = requested_ids if requested_ids else sorted(rows_by_id)
    candidates = [rows_by_id[rid] for rid in selected_ids if rid in rows_by_id]

    missing_ids = [rid for rid in selected_ids if rid not in rows_by_id]
    conflict = bool(candidates and missing_ids)
    submitted_by_id = {
        rid: item for item in request.transactions
        if (rid := _row_id(item.get("row_id"))) is not None
    }
    for candidate in candidates:
        supplied = submitted_by_id.get(candidate["row_id"])
        if supplied is None:
            continue
        for field in _SOURCE_FIELDS:
            if field in supplied and supplied[field] is not None and not _same_field(field, supplied[field], candidate.get(field)):
                conflict = True

    refs: Dict[str, int] = {}
    for candidate in candidates:
        ref = _reference(candidate.get("reference_number"))
        if ref:
            refs[ref] = refs.get(ref, 0) + 1
    # Repeated source references may indicate installments, duplicated rows,
    # or ambiguity. Without a persisted invoice-payment link, do not resolve it.
    if any(count > 1 for count in refs.values()):
        conflict = True

    if conflict:
        candidate_state = EvidenceState.CONFLICT
    elif candidates:
        candidate_state = EvidenceState.PRESENT
    else:
        candidate_state = EvidenceState.MISSING

    return candidates, ReconciliationEvidence(
        transaction_candidate=candidate_state,
        bank=EvidenceState.UNKNOWN,
        ledger=EvidenceState.UNKNOWN,
    )
