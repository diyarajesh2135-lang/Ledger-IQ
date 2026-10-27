"""Provider abstraction for optional LLM features.

Two entry points:

* ``generate_answer``  — free-text grounded answer (policy Q&A).
* ``complete_json``    — structured JSON output for audit features. Responses
  are parsed and handed to the caller's validator; transient failures and
  invalid output are retried a bounded number of times.

Supported providers (all speak the OpenAI chat-completions protocol):

* ``openai``             — https://api.openai.com/v1
* ``groq``               — https://api.groq.com/openai/v1
* ``openai_compatible``  — any endpoint set in ``LLM_BASE_URL`` (OpenRouter,
                           Ollama, vLLM, Azure-style proxies …)

Credentials stay on the server. Provider error bodies, headers and keys are
never surfaced to callers or logs.
"""
from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import httpx

from app.config import Settings, get_settings
from app.logging_config import get_logger

logger = get_logger(__name__)

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
}
DEFAULT_MODELS = {
    "openai": "gpt-6-luna",
    "groq": "openai/gpt-oss-120b",
}
SUPPORTED_PROVIDERS = ("openai", "groq", "openai_compatible")


@dataclass(frozen=True)
class LLMGenerationResult:
    """Provider-neutral result for a free-text generation attempt."""

    answer: Optional[str]
    provider: str
    model: Optional[str]
    status: str
    error: Optional[str] = None


@dataclass
class JSONCompletion:
    """Result of a structured completion, including execution metadata."""

    data: Optional[Dict[str, Any]]
    provider: str
    model: Optional[str]
    status: str  # GENERATED | INVALID_OUTPUT | GENERATION_FAILED | UNAVAILABLE_NO_LLM_CONFIGURED
    attempts: int = 0
    latency_ms: int = 0
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cost_usd: Optional[float] = None
    error: Optional[str] = None
    validation_errors: List[str] = field(default_factory=list)


Validator = Callable[[Dict[str, Any]], List[str]]


class LLMProvider(ABC):
    """Common contract implemented by all providers."""

    provider_name: str
    model: Optional[str] = None

    @property
    def available(self) -> bool:
        return True

    @abstractmethod
    def generate_answer(self, prompt: str, context: Optional[str] = None) -> LLMGenerationResult:
        """Generate an answer from a prompt and optional grounded context."""
        raise NotImplementedError

    def complete_json(self, messages: List[Dict[str, str]], validator: Optional[Validator] = None) -> JSONCompletion:
        return JSONCompletion(data=None, provider=self.provider_name, model=self.model,
                              status="UNAVAILABLE_NO_LLM_CONFIGURED", error="Structured output is not supported by this provider.")


class NullLLMProvider(LLMProvider):
    """Explicitly reports unavailable generation without fabricating text."""

    provider_name = "none"

    def __init__(self, model: Optional[str] = None) -> None:
        self.model = model

    @property
    def available(self) -> bool:
        return False

    def generate_answer(self, prompt: str, context: Optional[str] = None) -> LLMGenerationResult:
        return LLMGenerationResult(
            answer=None,
            provider=self.provider_name,
            model=self.model,
            status="UNAVAILABLE_NO_LLM_CONFIGURED",
            error="No LLM provider and API key are configured.",
        )

    def complete_json(self, messages, validator=None) -> JSONCompletion:
        return JSONCompletion(data=None, provider=self.provider_name, model=self.model,
                              status="UNAVAILABLE_NO_LLM_CONFIGURED", error="No LLM provider and API key are configured.")


class OpenAIProvider(LLMProvider):
    """OpenAI-compatible chat-completions provider using an API key from config."""

    provider_name = "openai"

    def __init__(
        self,
        settings: Optional[Settings] = None,
        http_client: Optional[Any] = None,
        api_base: Optional[str] = None,
        provider_name: Optional[str] = None,
    ) -> None:
        self.settings = settings or get_settings()
        if not self.settings.LLM_API_KEY:
            raise ValueError("An LLM_API_KEY is required for the OpenAI provider")
        if provider_name:
            self.provider_name = provider_name
        self.api_key = self.settings.LLM_API_KEY
        self.model = self.settings.LLM_MODEL or DEFAULT_MODELS.get(self.provider_name, DEFAULT_MODELS["openai"])
        base = api_base or self.settings.LLM_BASE_URL or DEFAULT_BASE_URLS.get(self.provider_name, DEFAULT_BASE_URLS["openai"])
        self.api_base = base.rstrip("/")
        self.max_retries = max(0, int(self.settings.LLM_MAX_RETRIES))
        self.http_client = http_client or httpx.Client(timeout=float(self.settings.LLM_TIMEOUT_SECONDS))
        # Some reasoning models reject temperature (or JSON mode); learned per process on first 400.
        self._omit_params: set = set()
        self.reasoning_effort = (getattr(self.settings, "LLM_REASONING_EFFORT", None) or "").strip() or None

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    def generate_answer(self, prompt: str, context: Optional[str] = None) -> LLMGenerationResult:
        if not isinstance(prompt, str) or not prompt.strip():
            return LLMGenerationResult(answer=None, provider=self.provider_name, model=self.model,
                                       status="GENERATION_FAILED", error="Prompt must be a non-empty string.")
        messages = []
        if context:
            messages.append({"role": "system", "content": context})
        messages.append({"role": "user", "content": prompt})
        payload: Dict[str, Any] = {"model": self.model, "messages": messages}
        try:
            response = self.http_client.post(f"{self.api_base}/chat/completions", headers=self._headers(), json=payload)
            response.raise_for_status()
            answer = response.json()["choices"][0]["message"]["content"]
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("Provider returned an empty answer")
            return LLMGenerationResult(answer=answer, provider=self.provider_name, model=self.model, status="GENERATED")
        except Exception:
            # Never expose provider response bodies, request headers, API keys,
            # or raw exception text to callers.
            return LLMGenerationResult(answer=None, provider=self.provider_name, model=self.model,
                                       status="GENERATION_FAILED", error="The configured LLM provider failed to generate an answer.")

    @staticmethod
    def _rejected_param(response: Any, payload: Dict[str, Any]) -> Optional[str]:
        """Return the optional parameter a 400 error complains about, if any (never logs the body)."""
        try:
            body = response.json()
            err = body.get("error") or {}
            text = " ".join(str(err.get(k) or "") for k in ("param", "message", "code")).lower()
        except Exception:
            return None
        for param in ("temperature", "reasoning_effort", "response_format"):
            if param in payload and param in text:
                return param
        return None

    def _cost(self, input_tokens: Optional[int], output_tokens: Optional[int]) -> Optional[float]:
        pin, pout = self.settings.LLM_PRICE_INPUT_PER_1M, self.settings.LLM_PRICE_OUTPUT_PER_1M
        if pin is None or pout is None or input_tokens is None or output_tokens is None:
            return None
        return round(input_tokens / 1e6 * pin + output_tokens / 1e6 * pout, 6)

    def complete_json(self, messages: List[Dict[str, str]], validator: Optional[Validator] = None) -> JSONCompletion:
        result = JSONCompletion(data=None, provider=self.provider_name, model=self.model, status="GENERATION_FAILED")
        convo = list(messages)
        started = time.perf_counter()
        in_tok = out_tok = 0
        for attempt in range(1, self.max_retries + 2):
            result.attempts = attempt
            payload: Dict[str, Any] = {"model": self.model, "messages": convo, "temperature": 0,
                                       "response_format": {"type": "json_object"}}
            if self.reasoning_effort:
                payload["reasoning_effort"] = self.reasoning_effort
            for param in self._omit_params:
                payload.pop(param, None)
            try:
                response = self.http_client.post(f"{self.api_base}/chat/completions", headers=self._headers(), json=payload)
                status_code = getattr(response, "status_code", 200)
                if status_code == 400:
                    rejected = self._rejected_param(response, payload)
                    if rejected:
                        # Model does not accept this optional parameter: drop it and retry (does not use up an attempt).
                        self._omit_params.add(rejected)
                        logger.info("LLM model %s rejected parameter %s; retrying without it", self.model, rejected)
                        payload.pop(rejected, None)
                        response = self.http_client.post(f"{self.api_base}/chat/completions", headers=self._headers(), json=payload)
                        status_code = getattr(response, "status_code", 200)
                        if status_code == 400:
                            rejected = self._rejected_param(response, payload)
                            if rejected:
                                self._omit_params.add(rejected)
                                payload.pop(rejected, None)
                                response = self.http_client.post(f"{self.api_base}/chat/completions", headers=self._headers(), json=payload)
                                status_code = getattr(response, "status_code", 200)
                if status_code in (408, 409, 429) or status_code >= 500:
                    result.error = f"Provider returned HTTP {status_code}."
                    # Free tiers rate-limit per minute; honour Retry-After (capped) before retrying.
                    try:
                        wait = float((getattr(response, "headers", None) or {}).get("retry-after") or 0)
                    except (TypeError, ValueError):
                        wait = 0.0
                    time.sleep(min(20.0, wait) if wait > 0 else min(2.0, 0.5 * attempt))
                    continue
                response.raise_for_status()
                body = response.json()
                usage = body.get("usage") or {}
                in_tok += int(usage.get("prompt_tokens") or 0)
                out_tok += int(usage.get("completion_tokens") or 0)
                content = body["choices"][0]["message"]["content"]
                data = json.loads(content)
                if not isinstance(data, dict):
                    raise ValueError("Top-level JSON value must be an object")
            except (httpx.TimeoutException, httpx.TransportError):
                result.error = "Provider request timed out or the connection failed."
                continue
            except (ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError):
                result.status = "INVALID_OUTPUT"
                result.error = "Provider returned output that is not valid JSON."
                convo = list(messages) + [{"role": "user", "content": "Your previous reply was not a single valid JSON object. Reply again with only the JSON object."}]
                continue
            except Exception:
                result.error = "The configured LLM provider failed to generate an answer."
                break
            problems = validator(data) if validator else []
            if problems:
                result.status = "INVALID_OUTPUT"
                result.validation_errors = problems
                result.error = "Provider output failed validation."
                convo = list(messages) + [{"role": "user", "content": "Your previous reply did not satisfy the schema: " + "; ".join(problems[:5]) + ". Reply again with only a corrected JSON object."}]
                continue
            result.data, result.status, result.error, result.validation_errors = data, "GENERATED", None, []
            break
        result.latency_ms = int((time.perf_counter() - started) * 1000)
        result.input_tokens = in_tok or None
        result.output_tokens = out_tok or None
        result.cost_usd = self._cost(result.input_tokens, result.output_tokens)
        if result.status != "GENERATED":
            logger.warning("LLM structured completion failed: provider=%s model=%s status=%s attempts=%d",
                           self.provider_name, self.model, result.status, result.attempts)
        return result


def get_llm_provider(settings: Optional[Settings] = None) -> LLMProvider:
    """Select the configured provider, safely falling back to NullLLMProvider."""
    config = settings or get_settings()
    provider = (config.LLM_PROVIDER or "").strip().lower()
    if provider in SUPPORTED_PROVIDERS and config.LLM_API_KEY:
        if provider == "openai_compatible" and not config.LLM_BASE_URL:
            logger.warning("LLM_PROVIDER=openai_compatible requires LLM_BASE_URL; AI features disabled.")
            return NullLLMProvider(model=config.LLM_MODEL)
        return OpenAIProvider(settings=config, provider_name=provider)
    return NullLLMProvider(model=config.LLM_MODEL)
