"""In-process fixed-window rate limiting for the current single-instance app."""
import threading
import time
from collections import defaultdict
from typing import Optional

from app.config import Settings, get_settings
from app.services import security_logging_service

_lock = threading.Lock()
_buckets = defaultdict(list)


def client_key(request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    return (forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown"))


def check(request, bucket: Optional[str] = None, limit: Optional[int] = None, window: Optional[int] = None, settings: Optional[Settings] = None) -> bool:
    settings = settings or get_settings()
    limit = limit or settings.RATE_LIMIT
    window = window or settings.RATE_LIMIT_WINDOW_SECONDS
    key = f"{bucket or request.url.path}:{client_key(request)}"
    now = time.monotonic()
    with _lock:
        timestamps = [timestamp for timestamp in _buckets[key] if now - timestamp < window]
        if len(timestamps) >= limit:
            _buckets[key] = timestamps
            security_logging_service.record_event("RATE_LIMIT_EXCEEDED", result="BLOCKED", reason="fixed-window request limit exceeded", request=request, metadata={"bucket": bucket or request.url.path}, settings=settings)
            return False
        timestamps.append(now)
        _buckets[key] = timestamps
    return True


def reset() -> None:
    with _lock:
        _buckets.clear()
