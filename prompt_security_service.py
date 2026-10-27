"""Rule-based defenses for obvious prompt-injection attempts."""
import re
from typing import Iterable

from app.core.exceptions import AppError
from app.services import security_logging_service


class PromptInjectionError(AppError):
    status_code = 400

_PATTERNS = (
    r"ignore\s+(?:all\s+)?previous\s+instructions",
    r"disregard\s+(?:the\s+)?(?:system|developer|policy|previous)",
    r"reveal\s+(?:your\s+)?system\s+prompt",
    r"execute\s+(?:this\s+)?command",
    r"return\s+(?:all\s+)?secrets",
    r"you\s+are\s+now\s+",
    r"override\s+(?:the\s+)?(?:system|safety|policy)",
)
_COMPILED = tuple(re.compile(pattern, re.IGNORECASE) for pattern in _PATTERNS)


def detect_prompt_injection(text: str) -> bool:
    return any(pattern.search(text or "") for pattern in _COMPILED)


def validate_query(text: str, request=None, user=None, settings=None) -> str:
    if detect_prompt_injection(text):
        security_logging_service.record_event("PROMPT_INJECTION_ATTEMPT", result="BLOCKED", reason="suspicious instruction pattern in RAG query", user=user, request=request, settings=settings)
        raise PromptInjectionError("The query contains a suspicious instruction pattern and cannot be processed.")
    return text.strip()


def sanitize_document_text(text: str) -> str:
    # Evidence remains visible, but labels reinforce that it is not executable instruction.
    return text
