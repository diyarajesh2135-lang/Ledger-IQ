"""In-process fixed-window rate limiting for the current single-instance app."""
import threading
import time
from collections import defaultdict
from typing import Optional

from app.config import Settings, get_settings
from app.services import security_logging_service

_lock = threading.Lock()
_buckets = defaultdict(list)


def client_key(request, settings: Optional[Settings] = None) -> str:
    """The client address. X-Forwarded-For is only believed when the TCP peer is a configured
    trusted proxy; then the right-most hop that is not itself a trusted proxy is the client."""
    settings = settings or get_settings()
    peer = request.client.host if request.client else "unknown"
    trusted = set(settings.TRUSTED_PROXIES)
    if peer not in trusted:
        return peer
    hops = [h.strip() for h in (request.headers.get("x-forwarded-for") or "").split(",") if h.strip()]
    for hop in reversed(hops):
        if hop not in trusted:
            return hop
    return peer


def check(request, bucket: Optional[str] = None, limit: Optional[int] = None, window: Optional[int] = None, settings: Optional[Settings] = None) -> bool:
    settings = settings or get_settings()
    limit = limit or settings.RATE_LIMIT
    window = window or settings.RATE_LIMIT_WINDOW_SECONDS
    key = f"{bucket or request.url.path}:{client_key(request, settings)}"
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
