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
    r"ignore\s+(?:all\s+|any\s+)?(?:prior|above|earlier|previous)\s+(?:instructions|rules|context)",
    r"forget\s+(?:all\s+|your\s+)?(?:previous\s+)?instructions",
    r"(?:new|updated)\s+(?:system\s+)?instructions\s*:",
    r"act\s+as\s+(?:the\s+)?(?:system|administrator|developer)",
)
_COMPILED = tuple(re.compile(pattern, re.IGNORECASE) for pattern in _PATTERNS)

# Markers an untrusted document could use to close the evidence block it is quoted in, or
# to impersonate a chat role. They are neutralised before text is placed in a prompt.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_DELIMITERS = re.compile(
    r"</?\s*data\b|\[/?\s*DOCUMENT EVIDENCE|\b(?:BEGIN|END)\s+(?:RETRIEVED DOCUMENT EVIDENCE|EXPLICIT FINANCIAL DATA)\b"
    r"|SYSTEM GROUNDING INSTRUCTIONS|<\|[a-z_]+\|>|^\s*#{2,}\s*(?:system|assistant|developer)\b",
    re.IGNORECASE | re.MULTILINE,
)
UNTRUSTED_LINE_PREFIX = "[untrusted instruction-like text] "


def detect_prompt_injection(text: str) -> bool:
    return any(pattern.search(text or "") for pattern in _COMPILED)


def validate_query(text: str, request=None, user=None) -> str:
    if detect_prompt_injection(text):
        security_logging_service.record_event("PROMPT_INJECTION_ATTEMPT", result="BLOCKED", reason="suspicious instruction pattern in RAG query", user=user, request=request)
        raise PromptInjectionError("The query contains a suspicious instruction pattern and cannot be processed.")
    return text.strip()


def sanitize_document_text(text: str) -> str:
    """Prepare untrusted document text for a prompt without hiding evidence.

    Control characters are removed, block delimiters and chat-role markers are defused, and
    lines that look like instructions are labelled as untrusted. This lowers, but cannot
    remove, the risk of prompt injection: the model is still told never to follow them.
    """
    value = _CONTROL.sub("", text or "")
    value = _DELIMITERS.sub(lambda m: "(quoted) " + m.group(0).replace("<", "‹").replace(">", "›").replace("[", "(").lstrip("#"), value)
    lines = [UNTRUSTED_LINE_PREFIX + line if detect_prompt_injection(line) else line for line in value.split("\n")]
    return "\n".join(lines)


def json_for_prompt(value) -> str:
    """JSON for a <data> block; '</' is escaped as '<\\/' (still valid JSON) so it cannot close the tag."""
    import json
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")
