"""Filesystem persistence for invoice originals and processing artifacts."""
import json
import os
from pathlib import Path
from typing import Any, Dict, List

from app.config import Settings


def _root(settings: Settings) -> Path:
    root = settings.DATA_DIR / "invoices"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _path(invoice_id: str, settings: Settings) -> Path:
    return _root(settings) / f"{invoice_id}.json"


def atomic_write_bytes(path: Path, content: bytes) -> None:
    """Write to a temporary file in the same folder, then rename: readers never see a half-written file."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(content)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save(record: Dict[str, Any], settings: Settings) -> Dict[str, Any]:
    atomic_write_bytes(_path(record["invoice_id"], settings), json.dumps(record, ensure_ascii=False, indent=2, default=str).encode("utf-8"))
    return record


def original_path(invoice_id: str, extension: str, settings: Settings) -> Path:
    return _root(settings) / f"{invoice_id}{extension}"


def get(invoice_id: str, settings: Settings) -> Dict[str, Any]:
    path = _path(invoice_id, settings)
    if not path.exists():
        raise FileNotFoundError(invoice_id)
    return json.loads(path.read_text(encoding="utf-8"))


def list_all(settings: Settings) -> List[Dict[str, Any]]:
    records = []
    for path in sorted(p for p in _root(settings).glob("*.json") if not p.name.startswith(".")):
        try: records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError): continue
    return records
