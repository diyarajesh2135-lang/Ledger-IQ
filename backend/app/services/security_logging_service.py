"""Structured security-event logging distinct from business audit findings."""
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional
from uuid import uuid4

from app.config import Settings, get_settings


def _path(settings: Settings) -> Path:
    root = settings.DATA_DIR / "security"
    root.mkdir(parents=True, exist_ok=True)
    return root / "security_events.jsonl"


def _request_id(request: Any) -> Optional[str]:
    return getattr(getattr(request, "state", None), "request_id", None) if request else None


def record_event(
    event_type: str,
    result: str,
    reason: Optional[str] = None,
    user: Optional[Dict[str, Any]] = None,
    request: Any = None,
    resource: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    settings = settings or get_settings()
    safe_metadata = metadata or {}
    # Never accept raw credentials, tokens, passwords, or financial payloads in event metadata.
    forbidden = {"password", "password_hash", "authorization", "token", "api_key", "jwt", "amount", "financial_data"}
    safe_metadata = {key: value for key, value in safe_metadata.items() if key.lower() not in forbidden}
    event = {
        "event_id": uuid4().hex,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": event_type,
        "user_id": user.get("user_id") if user else None,
        "organization_id": user.get("organization_id") if user else None,
        "request_id": _request_id(request),
        "resource": resource or (str(request.url.path) if request else None),
        "result": result,
        "reason": reason,
        "metadata": safe_metadata,
    }
    with _path(settings).open("a", encoding="utf-8") as file:
        file.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def list_events(settings: Optional[Settings] = None, limit: int = 100) -> list[Dict[str, Any]]:
    settings = settings or get_settings()
    path = _path(settings)
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return list(reversed(events))


def summary(settings: Optional[Settings] = None) -> Dict[str, Any]:
    events = list_events(settings, limit=10000)
    counts = Counter(event.get("event_type", "UNKNOWN") for event in events)
    return {
        "total_events": len(events),
        "event_counts": dict(counts),
        "blocked_attempts": sum(1 for event in events if event.get("result") == "BLOCKED"),
        "failed_authentication_count": counts.get("AUTHENTICATION_FAILURE", 0),
        "rate_limit_events": counts.get("RATE_LIMIT_EXCEEDED", 0),
        "prompt_injection_events": counts.get("PROMPT_INJECTION_ATTEMPT", 0),
        "recent_events": events[:20],
    }
