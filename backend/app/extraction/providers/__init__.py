"""Pluggable LLM providers. Switch with the LLM_PROVIDER environment variable:
gemini (default, free tier) | anthropic | ollama (local, free) | mock (tests/offline).
"""
from __future__ import annotations

import base64
import json
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable

from ...config import LLMSettings, llm_settings

log = logging.getLogger(__name__)


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = False, overloaded: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.overloaded = overloaded  # the service is busy: another model may still answer


class LLMProvider(ABC):
    name: str = "base"
    model: str = ""

    @abstractmethod
    def generate_json(self, system: str, user: str, schema: dict, images: list[bytes] | None = None) -> str:
        """Return the model's raw JSON text for the prompt and JSON schema.
        `images` are JPEG page images for scanned pages (vision-assisted extraction)."""


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, s: LLMSettings):
        if not s.gemini_api_key:
            raise LLMError("GEMINI_API_KEY is not set. Add it to your .env file.")
        from google import genai

        self.model = s.gemini_model
        # Backup models tried at once when the main one is overloaded (429/500/503/504).
        self.fallback_models = [m for m in s.gemini_fallback_models if m and m != s.gemini_model]
        self.last_model_used = self.model
        self.thinking_level = s.gemini_thinking_level
        self.max_output_tokens = s.max_output_tokens
        self.use_schema = s.gemini_use_schema
        self.last_call: dict = {}  # timing/token diagnostics of the latest request (shown by check_llm)
        self._client = genai.Client(api_key=s.gemini_api_key, http_options={"timeout": int(s.timeout_s * 1000)})

    # Gemini 2.x models take a token budget instead of a level.
    _BUDGETS = {"minimal": 0, "low": 512, "medium": 2048, "high": -1}

    def _thinking_config(self, types, model: str):
        level = self.thinking_level.lower()
        if not level:
            return None
        if model.startswith("gemini-2"):
            return types.ThinkingConfig(thinking_budget=self._BUDGETS.get(level, -1))
        return types.ThinkingConfig(thinking_level=level.upper())

    def generate_json(self, system: str, user: str, schema: dict, images: list[bytes] | None = None) -> str:
        from google.genai import errors, types

        contents: list = [types.Part.from_bytes(data=img, mime_type="image/jpeg") for img in images or []]
        contents.append(user)
        if not self.use_schema:
            system = f"{system}\n\nReturn JSON that matches this JSON schema exactly:\n{json.dumps(schema)}"
        last_exc: LLMError | None = None
        for model in [self.model, *self.fallback_models]:
            try:
                text = self._generate(model, contents, system, schema, types, errors)
                if model != self.model:
                    log.warning("Gemini model %s overloaded; answered by fallback %s", self.model, model)
                self.last_model_used = model
                return text
            except LLMError as exc:
                last_exc = exc
                if not exc.overloaded:
                    raise
        raise last_exc  # every model overloaded: the extractor retries with backoff

    def _generate(self, model, contents, system, schema, types, errors) -> str:
        started = time.monotonic()
        try:
            resp = self._client.models.generate_content(
                model=model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_json_schema=schema if self.use_schema else None,
                    temperature=0,
                    max_output_tokens=self.max_output_tokens,
                    thinking_config=self._thinking_config(types, model),
                ),
            )
        except errors.APIError as exc:
            busy = exc.code in (429, 500, 502, 503, 504)
            raise LLMError(f"Gemini error {exc.code}: {exc.message}", retryable=busy, overloaded=busy) from exc
        except Exception as exc:  # network/timeouts
            raise LLMError(f"Gemini request failed: {exc}", retryable=True) from exc
        usage = getattr(resp, "usage_metadata", None)
        candidates = getattr(resp, "candidates", None) or []
        finish = str(getattr(candidates[0], "finish_reason", "") or "") if candidates else ""
        self.last_call = {
            "seconds": round(time.monotonic() - started, 1),
            "finish_reason": finish.rsplit(".", 1)[-1],
            "output_tokens": getattr(usage, "candidates_token_count", None),
            "thinking_tokens": getattr(usage, "thoughts_token_count", None),
        }
        if "MAX_TOKENS" in finish:
            raise LLMError(f"Gemini answer was cut off at {self.max_output_tokens} tokens.", retryable=True)
        if not resp.text:
            raise LLMError("Gemini returned an empty response.", retryable=True)
        return resp.text


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, s: LLMSettings):
        if not s.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is not set. Add it to your .env file.")
        import anthropic

        self.model = s.anthropic_model
        self._client = anthropic.Anthropic(api_key=s.anthropic_api_key, timeout=s.timeout_s, max_retries=0)

    def generate_json(self, system: str, user: str, schema: dict, images: list[bytes] | None = None) -> str:
        import anthropic

        content: list[dict] = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(img).decode()}}
            for img in images or []
        ]
        content.append({"type": "text", "text": user})
        # Forcing a single tool call is the most reliable way to get schema-shaped JSON from Claude.
        try:
            msg = self._client.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": content}],
                tools=[{"name": "record_invoices", "description": "Record the extracted invoices.", "input_schema": schema}],
                tool_choice={"type": "tool", "name": "record_invoices"},
            )
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Claude error {exc.status_code}: {exc.message}", retryable=exc.status_code in (429, 500, 529)) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"Claude request failed: {exc}", retryable=True) from exc
        for block in msg.content:
            if block.type == "tool_use":
                return json.dumps(block.input)
        raise LLMError("Claude did not return structured output.", retryable=True)


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, s: LLMSettings):
        self.model = s.ollama_model
        self._url = s.ollama_url.rstrip("/")
        self._timeout = s.timeout_s * 3  # local CPU inference is slower

    def generate_json(self, system: str, user: str, schema: dict, images: list[bytes] | None = None) -> str:
        import httpx

        user_msg: dict = {"role": "user", "content": user}
        if images:  # only vision models (e.g. qwen2.5vl, llama3.2-vision) use these
            user_msg["images"] = [base64.b64encode(i).decode() for i in images]
        try:
            r = httpx.post(f"{self._url}/api/chat", timeout=self._timeout, json={
                "model": self.model, "stream": False, "format": schema, "options": {"temperature": 0},
                "messages": [{"role": "system", "content": system}, user_msg],
            })
            r.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"Ollama error {exc.response.status_code}", retryable=exc.response.status_code >= 500) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama not reachable at {self._url}: {exc}", retryable=True) from exc
        return r.json()["message"]["content"]


class MockProvider(LLMProvider):
    """Deterministic stand-in for tests. `responder(user_prompt)` returns the JSON text."""

    name = "mock"

    def __init__(self, responder: Callable[[str], str | dict] | None = None, model: str = "mock-1"):
        self.model = model
        self.calls: list[str] = []
        self.images: list[int] = []  # number of images sent per call
        self._responder = responder or (lambda _u: {"invoices": []})

    def generate_json(self, system: str, user: str, schema: dict, images: list[bytes] | None = None) -> str:
        self.calls.append(user)
        self.images.append(len(images or []))
        out = self._responder(user)
        if isinstance(out, Exception):
            raise out
        return out if isinstance(out, str) else json.dumps(out)


def get_provider(name: str | None = None) -> LLMProvider:
    s = llm_settings()
    name = (name or s.provider).lower()
    if name == "gemini":
        return GeminiProvider(s)
    if name in ("anthropic", "claude"):
        return AnthropicProvider(s)
    if name == "ollama":
        return OllamaProvider(s)
    if name == "mock":
        return MockProvider()
    raise LLMError(f"Unknown LLM_PROVIDER '{name}'. Use gemini, anthropic, ollama or mock.")
