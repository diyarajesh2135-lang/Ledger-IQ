"""Filesystem-backed persistence for audit runs and human reviews."""
import json
from pathlib import Path
from typing import Any, Dict, List

from app.config import Settings


def _root(settings: Settings) -> Path:
    root = settings.DATA_DIR / "audit"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _path(dataset_id: str, settings: Settings) -> Path:
    return _root(settings) / f"{dataset_id}.json"


def save_run(dataset_id: str, payload: Dict[str, Any], settings: Settings) -> Dict[str, Any]:
    _path(dataset_id, settings).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


def get_run(dataset_id: str, settings: Settings) -> Dict[str, Any]:
    path = _path(dataset_id, settings)
    if not path.exists():
        return {"dataset_id": dataset_id, "findings": [], "summary": None}
    return json.loads(path.read_text(encoding="utf-8"))


def list_findings(dataset_id: str, settings: Settings) -> List[Dict[str, Any]]:
    return list(get_run(dataset_id, settings).get("findings", []))
