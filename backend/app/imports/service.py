"""Staged CSV import: upload → preview & mapping → validation → commit.

The original file is kept byte-for-byte under data/imports/<import_id>/, the
mapping and options are stored with the import, and committing writes the
normalised transactions to SQLite plus the processed CSV that the analysis
pipeline reads. Validation is re-run from the stored file at commit time, so
what is committed is exactly what the final validation describes.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from app.config import Settings
from app.db import connect, transaction
from app.imports import fields as F
from app.imports.parsing import ParseError, ParsedTable, parse_file
from app.imports.validation import normalise_options, preview_records, validate_rows
from app.logging_config import get_logger

logger = get_logger(__name__)


class ImportError_(Exception):
    """Safe-to-show import problem (maps to HTTP 4xx)."""

    def __init__(self, message: str, status: int = 422, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message, self.status, self.details = message, status, details or {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dir(settings: Settings, import_id: str) -> Path:
    return Path(settings.DATA_DIR) / "imports" / import_id


def _row(row) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    data = dict(row)
    for key in ("headers_json", "mapping_json", "options_json", "validation_json"):
        raw = data.pop(key, None)
        data[key[:-5]] = json.loads(raw) if raw else None
    return data


def get_import(settings: Settings, import_id: str, organization_id: str) -> Dict[str, Any]:
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM imports WHERE import_id = ? AND organization_id = ?", (import_id, organization_id)).fetchone()
    data = _row(row)
    if data is None:
        raise ImportError_("Import not found.", 404)
    return data


def list_imports(settings: Settings, organization_id: str, limit: int = 100) -> List[Dict[str, Any]]:
    with connect(settings) as conn:
        rows = conn.execute("SELECT import_id, audit_id, status, filename, file_type, size_bytes, row_count, dataset_id, created_by, created_at, committed_at, "
                            "json_extract(validation_json, '$.summary') AS summary FROM imports WHERE organization_id = ? ORDER BY created_at DESC LIMIT ?",
                            (organization_id, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["summary"] = json.loads(d["summary"]) if d.get("summary") else None
        out.append(d)
    return out


def _load_table(settings: Settings, record: Dict[str, Any], header_row: Optional[int] = None) -> ParsedTable:
    content = Path(record["source_path"]).read_bytes()
    return parse_file(content, record["file_type"], header_row=header_row, max_rows=settings.MAX_ROWS_PER_UPLOAD)


def create_import(settings: Settings, *, organization_id: str, user_email: Optional[str], filename: str, content: bytes,
                  audit_id: Optional[str] = None) -> Dict[str, Any]:
    extension = Path(filename).suffix.lower()
    if not content:
        raise ImportError_("The file is empty.")
    max_bytes = int(settings.MAX_UPLOAD_SIZE_MB) * 1024 * 1024
    if len(content) > max_bytes:
        raise ImportError_(f"The file is larger than the {settings.MAX_UPLOAD_SIZE_MB} MB limit.", 413)
    try:
        table = parse_file(content, extension, max_rows=settings.MAX_ROWS_PER_UPLOAD)
    except ParseError as exc:
        raise ImportError_(str(exc), 415 if "Unsupported file type" in str(exc) else 422) from exc
    import_id = uuid.uuid4().hex
    folder = _dir(settings, import_id)
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / f"source{extension}"
    source.write_bytes(content)
    suggestion = F.suggest_mapping(table.headers, table.rows)
    mapping = {k: v["column"] for k, v in suggestion.items()}
    options = normalise_options({})
    record = {
        "import_id": import_id, "organization_id": organization_id, "audit_id": audit_id, "status": "uploaded",
        "filename": filename, "file_type": extension, "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
        "source_path": str(source), "encoding": table.encoding, "delimiter": table.delimiter,
        "headers_json": json.dumps(table.headers), "row_count": len(table.rows),
        "mapping_json": json.dumps(mapping), "options_json": json.dumps({**options, "header_row": table.header_row}),
        "validation_json": None, "dataset_id": None, "created_by": user_email, "created_at": _now(), "updated_at": _now(),
    }
    with transaction(settings) as conn:
        conn.execute(f"INSERT INTO imports ({', '.join(record)}) VALUES ({', '.join('?' for _ in record)})", tuple(record.values()))
    logger.info("Import %s created: %d rows, %d columns", import_id, len(table.rows), len(table.headers))
    return {**get_import(settings, import_id, organization_id), "suggestion": suggestion, "parse_notes": table.notes}


def existing_fingerprints(settings: Settings, organization_id: str, exclude_dataset: Optional[str] = None) -> Dict[str, List[str]]:
    with connect(settings) as conn:
        rows = conn.execute("SELECT fingerprint, dataset_id, row_id FROM transactions WHERE organization_id = ? AND status = 'accepted' AND fingerprint IS NOT NULL "
                            "ORDER BY dataset_id, row_id", (organization_id,)).fetchall()
    out: Dict[str, List[str]] = {}
    for r in rows:
        if exclude_dataset and r["dataset_id"] == exclude_dataset:
            continue
        out.setdefault(r["fingerprint"], []).append(f"{r['dataset_id']}:{r['row_id']}")
    return out


def _audit_period(settings: Settings, organization_id: str, audit_id: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    if not audit_id:
        return None, None
    with connect(settings) as conn:
        row = conn.execute("SELECT period_start, period_end FROM audits WHERE audit_id = ? AND organization_id = ?", (audit_id, organization_id)).fetchone()
    return (row["period_start"], row["period_end"]) if row else (None, None)


def preview(settings: Settings, record: Dict[str, Any], limit: int = 20) -> Dict[str, Any]:
    table = _load_table(settings, record, (record.get("options") or {}).get("header_row"))
    return {"headers": table.headers, "rows": table.rows[:limit], "source_rows": table.source_rows[:limit],
            "row_count": len(table.rows), "notes": table.notes, "header_row": table.header_row}


def run_validation(settings: Settings, record: Dict[str, Any], mapping: Dict[str, Optional[str]], options: Dict[str, Any]) -> Tuple[Dict[str, Any], ParsedTable]:
    opts = normalise_options(options)
    try:
        table = _load_table(settings, record, opts.get("header_row"))
    except ParseError as exc:
        raise ImportError_(str(exc)) from exc
    result = validate_rows(table.headers, table.rows, table.source_rows, mapping, opts,
                           existing_fingerprints(settings, record["organization_id"]),
                           _audit_period(settings, record["organization_id"], record.get("audit_id")))
    with connect(settings) as conn:
        same_file = conn.execute("SELECT import_id, dataset_id, committed_at, filename FROM imports WHERE organization_id = ? AND sha256 = ? "
                                 "AND status = 'committed' AND import_id != ? ORDER BY committed_at DESC LIMIT 1",
                                 (record["organization_id"], record["sha256"], record["import_id"])).fetchone()
    if same_file:
        result["issues"].insert(0, {"code": "same_file", "severity": "warning", "count": None, "rows": [], "field": None,
                                    "message": f"This exact file was already imported on {same_file['committed_at'][:10]} ({same_file['filename']}). Importing it again creates a second copy of every row.",
                                    "dataset_id": same_file["dataset_id"]})
    result["options"] = {**opts, "date_format": result.get("date_format") or opts["date_format"],
                         "date_format_detected": opts["date_format"] == "auto"}
    return result, table


def validate(settings: Settings, record: Dict[str, Any], mapping: Dict[str, Optional[str]], options: Dict[str, Any]) -> Dict[str, Any]:
    if record["status"] == "committed":
        raise ImportError_("This import is already committed. Start a new import to change the mapping.", 409)
    result, _ = run_validation(settings, record, mapping, options)
    stored = {k: v for k, v in result.items() if k != "records"}
    stored["preview"] = preview_records(result["records"])
    clean_mapping = {k: v for k, v in mapping.items() if v}
    with transaction(settings) as conn:
        conn.execute("UPDATE imports SET status = ?, mapping_json = ?, options_json = ?, validation_json = ?, updated_at = ? WHERE import_id = ?",
                     ("validated", json.dumps(clean_mapping), json.dumps(normalise_options(options) | {"header_row": normalise_options(options).get("header_row")}),
                      json.dumps(stored, default=str), _now(), record["import_id"]))
    return stored


def _processed_frame(records: List[Dict[str, Any]]) -> pd.DataFrame:
    accepted = [r for r in records if r["status"] == "accepted"]
    df = pd.DataFrame({
        "row_id": [r["row_id"] for r in accepted],
        "transaction_date": pd.to_datetime([r["txn_date"] for r in accepted]),
        "description": [r["description"] for r in accepted],
        "amount": [r["amount"] for r in accepted],
        "transaction_type": ["credit" if r["amount"] > 0 else "debit" if r["amount"] < 0 else "unknown" for r in accepted],
        "category": [r["category"] for r in accepted],
        "account": [r["account"] for r in accepted],
        "balance": [r["balance"] for r in accepted],
        "reference_number": [r["reference"] for r in accepted],
        "currency": [r["currency"] for r in accepted],
        "counterparty": [r["counterparty"] for r in accepted],
    })
    if not df.empty:
        df["year"] = df["transaction_date"].dt.year
        df["month"] = df["transaction_date"].dt.month
        df["day_of_week"] = df["transaction_date"].dt.day_name()
        df["is_weekend"] = df["transaction_date"].dt.dayofweek.isin([5, 6])
    return df


def commit(settings: Settings, record: Dict[str, Any], *, user_email: Optional[str], acknowledge_rejections: bool = False) -> Dict[str, Any]:
    from app.services import dataset_store  # local import avoids a cycle at module import time

    if record["status"] == "committed":
        return {"dataset_id": record["dataset_id"], "already_committed": True, "summary": (record.get("validation") or {}).get("summary")}
    if record["status"] != "validated":
        raise ImportError_("Validate the mapping before importing.", 409)
    result, table = run_validation(settings, record, record.get("mapping") or {}, record.get("options") or {})
    if result["blocking"]:
        raise ImportError_("The import still has blocking problems. Fix the mapping and validate again.", 422,
                           {"issues": [i for i in result["issues"] if i["severity"] == "blocking"]})
    summary = result["summary"]
    if summary["rejected_rows"] and not acknowledge_rejections:
        raise ImportError_(f"{summary['rejected_rows']} row(s) will be rejected. Confirm to import the remaining rows.", 409,
                           {"rejected_rows": summary["rejected_rows"]})
    records = result["records"]
    for i, r in enumerate(records, start=1):
        r["row_id"] = i
    df = _processed_frame(records)
    mapping = record.get("mapping") or {}
    quality = {
        "total_rows_received": summary["total_rows"],
        "total_rows_after_cleaning": summary["accepted_rows"],
        "duplicate_rows_removed": 0,
        "possible_duplicate_rows": summary["possible_duplicate_rows"],
        "rows_rejected": summary["rejected_rows"],
        "rows_ignored_blank": summary["ignored_rows"],
        "rows_skipped_overlap": summary.get("skipped_overlap", 0),
        "rows_with_missing_amount": sum(1 for r in result.get("rejected", []) if "amount" in r["reason"].lower() or "number" in r["reason"].lower()),
        "rows_with_missing_date": sum(1 for r in result.get("rejected", []) if r["reason"] == "No date."),
        "rows_with_unparseable_date": sum(1 for r in result.get("rejected", []) if r["reason"].startswith("Date ")),
        "column_mappings": [{"canonical_field": f["key"], "source_column": mapping.get(f["key"]), "matched": bool(mapping.get(f["key"]))} for f in F.FIELDS],
        "issues": [{"issue_type": i["code"], "description": i["message"], "affected_rows": i.get("count") or 0} for i in result["issues"]],
    }
    meta = dataset_store.save_dataset(df, original_filename=record["filename"], settings=settings, extra_meta={
        "file_type": record["file_type"].lstrip("."), "quality_report": quality, "organization_id": record["organization_id"],
        "uploaded_by": user_email, "import_id": record["import_id"], "mapping": mapping, "currency": summary.get("currency"),
        "period": {"start": summary.get("date_from"), "end": summary.get("date_to")},
    })
    dataset_id = meta["dataset_id"]
    try:
        with transaction(settings) as conn:
            conn.executemany(
                "INSERT INTO transactions (organization_id, dataset_id, row_id, source_row, txn_date, description, amount, amount_minor, debit, credit, "
                "currency, reference, account, counterparty, category, balance, fingerprint, status, duplicate_of, raw_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(record["organization_id"], dataset_id, r["row_id"], r["source_row"], r["txn_date"], r["description"], r["amount"], r["amount_minor"],
                  r["debit"], r["credit"], r["currency"], r["reference"], r["account"], r["counterparty"], r["category"], r["balance"],
                  r["fingerprint"], r["status"], r["duplicate_of"], json.dumps(r["raw"], ensure_ascii=False)) for r in records])
            stored = {k: v for k, v in result.items() if k != "records"}
            stored["preview"] = preview_records(records)
            conn.execute("UPDATE imports SET status = 'committed', dataset_id = ?, validation_json = ?, committed_at = ?, updated_at = ? WHERE import_id = ?",
                         (dataset_id, json.dumps(stored, default=str), _now(), _now(), record["import_id"]))
            if record.get("audit_id"):
                conn.execute("UPDATE audits SET dataset_id = ?, updated_at = ? WHERE audit_id = ? AND organization_id = ?",
                             (dataset_id, _now(), record["audit_id"], record["organization_id"]))
    except Exception:
        # keep file store and database consistent: remove the processed files written above
        for suffix in (".csv", ".meta.json"):
            (settings.PROCESSED_DIR / f"{dataset_id}{suffix}").unlink(missing_ok=True)
        raise
    logger.info("Import %s committed as dataset %s (%d accepted, %d rejected)", record["import_id"], dataset_id, summary["accepted_rows"], summary["rejected_rows"])
    return {"dataset_id": dataset_id, "already_committed": False, "summary": summary}


def discard(settings: Settings, record: Dict[str, Any]) -> None:
    if record["status"] == "committed":
        raise ImportError_("A committed import cannot be discarded; its transactions are part of the record.", 409)
    with transaction(settings) as conn:
        conn.execute("UPDATE imports SET status = 'discarded', updated_at = ? WHERE import_id = ?", (_now(), record["import_id"]))


# ---------------------------------------------------------------------------
# legacy datasets (uploaded before staged imports existed)
# ---------------------------------------------------------------------------

def ensure_transactions(settings: Settings, dataset_id: str) -> int:
    """Backfill the transactions table from a processed CSV if it has no rows yet. Idempotent."""
    from app.services import dataset_store

    with connect(settings) as conn:
        if conn.execute("SELECT 1 FROM transactions WHERE dataset_id = ? LIMIT 1", (dataset_id,)).fetchone():
            return 0
    meta = dataset_store.load_dataset_meta(dataset_id, settings)
    if not meta.get("organization_id"):
        return 0
    df = dataset_store.load_dataset_df(dataset_id, settings)

    def val(row, key):
        v = row.get(key)
        return None if v is None or (isinstance(v, float) and pd.isna(v)) or (isinstance(v, str) and v.lower() == "nan") else v

    rows = []
    from app.imports.validation import fingerprint
    for row in df.to_dict(orient="records"):
        d = pd.Timestamp(row["transaction_date"]).date().isoformat() if pd.notna(row.get("transaction_date")) else None
        amount = float(row["amount"]) if pd.notna(row.get("amount")) else None
        minor = int(round(amount * 100)) if amount is not None else None
        desc = str(val(row, "description") or "")
        ref = val(row, "reference_number")
        rows.append((meta["organization_id"], dataset_id, int(row["row_id"]), None, d, desc, amount, minor,
                     -amount if amount and amount < 0 else 0.0, amount if amount and amount > 0 else 0.0,
                     val(row, "currency") or "INR", str(ref) if ref else None, val(row, "account"), None, val(row, "category"),
                     float(row["balance"]) if pd.notna(row.get("balance")) else None, fingerprint(d, minor, desc, str(ref or "")), "accepted", None, None))
    with transaction(settings) as conn:
        if conn.execute("SELECT 1 FROM transactions WHERE dataset_id = ? LIMIT 1", (dataset_id,)).fetchone():
            return 0
        conn.executemany("INSERT INTO transactions (organization_id, dataset_id, row_id, source_row, txn_date, description, amount, amount_minor, debit, credit, "
                         "currency, reference, account, counterparty, category, balance, fingerprint, status, duplicate_of, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)
