from dataclasses import dataclass

import httpx
import pytest

from app.config import Settings
from app.services.llm_provider import (
    LLMGenerationResult,
    LLMProvider,
    NullLLMProvider,
    OpenAIProvider,
    get_llm_provider,
)


class ConcreteProvider(LLMProvider):
    provider_name = "test"

    def generate_answer(self, prompt, context=None):
        return LLMGenerationResult(
            answer="test answer",
            provider=self.provider_name,
            model="test-model",
            status="GENERATED",
        )


@dataclass
class FakeResponse:
    body: dict
    status_code: int = 200

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "provider error",
                request=httpx.Request("POST", "https://provider.invalid"),
                response=httpx.Response(self.status_code),
            )

    def json(self):
        return self.body


class FakeHTTPClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, headers, json):
        self.calls.append({"url": url, "headers": headers, "json": json})
        return self.response


def _settings(**overrides):
    values = {
        "LLM_PROVIDER": "openai",
        "LLM_API_KEY": "test-key-from-config",
        "LLM_MODEL": "test-model",
    }
    values.update(overrides)
    return Settings(**values)


def test_provider_interface_is_abstract_and_concrete_provider_satisfies_contract():
    assert isinstance(ConcreteProvider(), LLMProvider)
    result = ConcreteProvider().generate_answer("question")
    assert result.status == "GENERATED"
    assert result.answer == "test answer"
    with pytest.raises(TypeError):
        LLMProvider()


def test_configuration_loading_and_model_are_used_without_hardcoded_key():
    settings = _settings()
    client = FakeHTTPClient(FakeResponse({"choices": [{"message": {"content": "answer"}}]}))
    provider = OpenAIProvider(settings=settings, http_client=client, api_base="https://mock.example/v1")

    result = provider.generate_answer("What is the policy?", context="Policy context")

    assert result.status == "GENERATED"
    assert result.answer == "answer"
    assert result.model == "test-model"
    assert client.calls[0]["headers"]["Authorization"] == "Bearer test-key-from-config"
    assert client.calls[0]["json"]["model"] == "test-model"
    assert "test-key-from-config" not in result.answer


def test_successful_generation_uses_mocked_api_response():
    client = FakeHTTPClient(FakeResponse({"choices": [{"message": {"content": "grounded answer"}}]}))
    provider = OpenAIProvider(settings=_settings(), http_client=client)

    result = provider.generate_answer("Question")

    assert result == LLMGenerationResult(
        answer="grounded answer",
        provider="openai",
        model="test-model",
        status="GENERATED",
        error=None,
    )
    assert client.calls[0]["json"]["messages"] == [{"role": "user", "content": "Question"}]


def test_provider_error_is_safe_and_does_not_expose_credentials():
    secret = "secret-key-that-must-not-leak"
    client = FakeHTTPClient(FakeResponse({"error": secret}, status_code=500))
    provider = OpenAIProvider(settings=_settings(LLM_API_KEY=secret), http_client=client)

    result = provider.generate_answer("Question")

    assert result.status == "GENERATION_FAILED"
    assert result.answer is None
    assert result.error == "The configured LLM provider failed to generate an answer."
    assert secret not in result.error


def test_null_provider_does_not_fabricate_answer():
    result = NullLLMProvider(model="test-model").generate_answer("Question", "Evidence")

    assert result.answer is None
    assert result.status == "UNAVAILABLE_NO_LLM_CONFIGURED"
    assert result.provider == "none"
    assert result.error is not None


def test_missing_api_key_uses_null_provider_factory():
    provider = get_llm_provider(_settings(LLM_API_KEY=None))

    assert isinstance(provider, NullLLMProvider)
    assert provider.generate_answer("Question").status == "UNAVAILABLE_NO_LLM_CONFIGURED"


def test_provider_without_api_key_cannot_be_constructed_directly():
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        OpenAIProvider(settings=_settings(LLM_API_KEY=None), http_client=FakeHTTPClient(FakeResponse({})))


def test_empty_prompt_is_handled_without_provider_call():
    client = FakeHTTPClient(FakeResponse({"choices": []}))
    provider = OpenAIProvider(settings=_settings(), http_client=client)

    result = provider.generate_answer("  ")

    assert result.status == "GENERATION_FAILED"
    assert result.answer is None
    assert client.calls == []


def test_complete_json_drops_parameters_a_model_rejects():
    """Reasoning models may reject temperature; the provider retries without it and remembers."""
    import json as _json
    from app.config import Settings
    from app.services.llm_provider import OpenAIProvider

    class Resp:
        def __init__(self, status, body):
            self.status_code, self._body, self.headers = status, body, {}
        def json(self):
            return self._body
        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError("http error")

    class Client:
        def __init__(self):
            self.payloads = []
        def post(self, url, headers=None, json=None):
            self.payloads.append(dict(json))
            if "temperature" in json:
                return Resp(400, {"error": {"message": "Unsupported value: 'temperature' does not support 0", "param": "temperature"}})
            return Resp(200, {"choices": [{"message": {"content": _json.dumps({"ok": True})}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}})

    client = Client()
    settings = Settings(LLM_PROVIDER="openai", LLM_API_KEY="test-key", LLM_MODEL="gpt-6-luna", LLM_REASONING_EFFORT="low")
    provider = OpenAIProvider(settings=settings, http_client=client)
    first = provider.complete_json([{"role": "user", "content": "x"}])
    assert first.status == "GENERATED" and first.data == {"ok": True} and first.attempts == 1
    assert client.payloads[0]["reasoning_effort"] == "low"
    second = provider.complete_json([{"role": "user", "content": "y"}])
    assert second.status == "GENERATED"
    assert "temperature" not in client.payloads[-1]  # remembered: no wasted call
    assert len(client.payloads) == 3
