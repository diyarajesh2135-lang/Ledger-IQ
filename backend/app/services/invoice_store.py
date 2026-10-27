"""Filesystem persistence for invoice originals and processing artifacts."""
import json
from pathlib import Path
from typing import Any, Dict, List

from app.config import Settings


def _root(settings: Settings) -> Path:
    root = settings.DATA_DIR / "invoices"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _path(invoice_id: str, settings: Settings) -> Path:
    return _root(settings) / f"{invoice_id}.json"


def save(record: Dict[str, Any], settings: Settings) -> Dict[str, Any]:
    _path(record["invoice_id"], settings).write_text(json.dumps(record, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return record


def get(invoice_id: str, settings: Settings) -> Dict[str, Any]:
    path = _path(invoice_id, settings)
    if not path.exists():
        raise FileNotFoundError(invoice_id)
    return json.loads(path.read_text(encoding="utf-8"))


def list_all(settings: Settings) -> List[Dict[str, Any]]:
    records = []
    for path in sorted(_root(settings).glob("*.json")):
        try: records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError): continue
    return records
