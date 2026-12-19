"""LLM provider adapters: request shape and error handling, with the vendor SDKs faked (no network)."""
import json
from types import SimpleNamespace

import pytest

from app.config import LLMSettings
from app.extraction.providers import AnthropicProvider, GeminiProvider, LLMError, OllamaProvider

SCHEMA = {"type": "object", "properties": {"invoices": {"type": "array"}}, "required": ["invoices"]}
IMG = b"\xff\xd8\xff fake jpeg"


# ---- Gemini ---------------------------------------------------------------------------
class _FakeGeminiModels:
    def __init__(self, behaviour):
        self.behaviour, self.kwargs = behaviour, None

    def generate_content(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return SimpleNamespace(text=self.behaviour)


def _gemini(behaviour):
    p = GeminiProvider(LLMSettings(gemini_api_key="k", gemini_model="gemini-test", gemini_fallback_models=[]))
    p._client = SimpleNamespace(models=_FakeGeminiModels(behaviour))
    return p


def test_gemini_sends_schema_system_prompt_and_images():
    p = _gemini('{"invoices": []}')
    assert p.generate_json("SYS", "USER", SCHEMA, images=[IMG]) == '{"invoices": []}'
    kw = p._client.models.kwargs
    assert kw["model"] == "gemini-test"
    assert kw["config"].response_mime_type == "application/json"
    assert kw["config"].response_json_schema == SCHEMA
    assert kw["config"].system_instruction == "SYS" and kw["config"].temperature == 0
    assert len(kw["contents"]) == 2 and kw["contents"][-1] == "USER"  # image part, then the text


@pytest.mark.parametrize("code,retryable", [(429, True), (503, True), (400, False), (401, False)])
def test_gemini_error_mapping(code, retryable):
    from google.genai import errors
    p = _gemini(errors.APIError(code, {"error": {"message": "boom", "status": "X"}}))
    with pytest.raises(LLMError) as exc:
        p.generate_json("S", "U", SCHEMA)
    assert exc.value.retryable is retryable


def test_gemini_empty_answer_is_retryable():
    with pytest.raises(LLMError) as exc:
        _gemini("").generate_json("S", "U", SCHEMA)
    assert exc.value.retryable


def test_gemini_caps_output_and_cut_off_answer_is_retryable():
    class Models(_FakeGeminiModels):
        def generate_content(self, **kwargs):
            self.kwargs = kwargs
            return SimpleNamespace(text='{"invoices": [', candidates=[SimpleNamespace(finish_reason="FinishReason.MAX_TOKENS")],
                                   usage_metadata=SimpleNamespace(candidates_token_count=8192, thoughts_token_count=10))
    p = GeminiProvider(LLMSettings(gemini_api_key="k", max_output_tokens=8192))
    p._client = SimpleNamespace(models=Models(None))
    with pytest.raises(LLMError) as exc:
        p.generate_json("S", "U", SCHEMA)
    assert exc.value.retryable and p._client.models.kwargs["config"].max_output_tokens == 8192
    assert p.last_call["finish_reason"] == "MAX_TOKENS" and p.last_call["output_tokens"] == 8192


def test_gemini_schema_in_prompt_mode():
    p = GeminiProvider(LLMSettings(gemini_api_key="k", gemini_use_schema=False))
    p._client = SimpleNamespace(models=_FakeGeminiModels('{"invoices": []}'))
    p.generate_json("SYS", "U", SCHEMA)
    cfg = p._client.models.kwargs["config"]
    assert cfg.response_json_schema is None and '"invoices"' in cfg.system_instruction
    assert cfg.response_mime_type == "application/json"


@pytest.mark.parametrize("model,level,expected", [
    ("gemini-3.8-flash", "low", {"thinking_level": "LOW"}),
    ("gemini-2.5-flash", "low", {"thinking_budget": 512}),
    ("gemini-2.5-flash", "minimal", {"thinking_budget": 0}),
    ("gemini-3.8-flash", "", None),
])
def test_gemini_thinking_config_per_model_family(model, level, expected):
    p = GeminiProvider(LLMSettings(gemini_api_key="k", gemini_model=model, gemini_thinking_level=level))
    p._client = SimpleNamespace(models=_FakeGeminiModels('{"invoices": []}'))
    p.generate_json("S", "U", SCHEMA)
    cfg = p._client.models.kwargs["config"].thinking_config
    if expected is None:
        assert cfg is None
    else:
        for k, v in expected.items():
            assert str(getattr(cfg, k)).endswith(str(v))


def test_gemini_falls_back_to_backup_model_when_overloaded():
    from google.genai import errors

    class Models:
        def __init__(self):
            self.models = []

        def generate_content(self, **kwargs):
            self.models.append(kwargs["model"])
            if kwargs["model"] == "main":
                raise errors.APIError(503, {"error": {"message": "high demand", "status": "UNAVAILABLE"}})
            return SimpleNamespace(text='{"invoices": []}')

    p = GeminiProvider(LLMSettings(gemini_api_key="k", gemini_model="main", gemini_fallback_models=["backup"]))
    p._client = SimpleNamespace(models=Models())
    assert p.generate_json("S", "U", SCHEMA) == '{"invoices": []}'
    assert p._client.models.models == ["main", "backup"] and p.last_model_used == "backup"


def test_gemini_bad_request_does_not_fall_back():
    from google.genai import errors
    p = GeminiProvider(LLMSettings(gemini_api_key="k", gemini_model="main", gemini_fallback_models=["backup"]))
    p._client = SimpleNamespace(models=_FakeGeminiModels(errors.APIError(400, {"error": {"message": "bad", "status": "X"}})))
    with pytest.raises(LLMError) as exc:
        p.generate_json("S", "U", SCHEMA)
    assert not exc.value.retryable


# ---- Claude ---------------------------------------------------------------------------
class _FakeMessages:
    def __init__(self, content):
        self.content, self.kwargs = content, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(content=self.content)


def test_claude_forces_tool_call_and_returns_its_input():
    p = AnthropicProvider(LLMSettings(anthropic_api_key="k", anthropic_model="claude-test"))
    msgs = _FakeMessages([SimpleNamespace(type="tool_use", input={"invoices": [{"x": 1}]})])
    p._client = SimpleNamespace(messages=msgs)
    out = p.generate_json("SYS", "USER", SCHEMA, images=[IMG])
    assert json.loads(out) == {"invoices": [{"x": 1}]}
    kw = msgs.kwargs
    assert kw["tool_choice"] == {"type": "tool", "name": "record_invoices"}
    assert kw["tools"][0]["input_schema"] == SCHEMA and kw["system"] == "SYS"
    content = kw["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[-1] == {"type": "text", "text": "USER"}


def test_claude_without_tool_use_is_retryable():
    p = AnthropicProvider(LLMSettings(anthropic_api_key="k"))
    p._client = SimpleNamespace(messages=_FakeMessages([SimpleNamespace(type="text", text="hi")]))
    with pytest.raises(LLMError) as exc:
        p.generate_json("S", "U", SCHEMA)
    assert exc.value.retryable


def test_claude_requires_key():
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider(LLMSettings(anthropic_api_key=None))


# ---- Ollama ---------------------------------------------------------------------------
def test_ollama_request_and_response(monkeypatch):
    import httpx
    seen = {}

    def fake_post(url, json, timeout):  # noqa: A002
        seen.update(url=url, body=json)
        return httpx.Response(200, json={"message": {"content": '{"invoices": []}'}}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    p = OllamaProvider(LLMSettings(ollama_url="http://ollama:11434/", ollama_model="qwen-test"))
    assert p.generate_json("SYS", "USER", SCHEMA, images=[IMG]) == '{"invoices": []}'
    assert seen["url"] == "http://ollama:11434/api/chat"
    assert seen["body"]["format"] == SCHEMA and seen["body"]["model"] == "qwen-test"
    assert seen["body"]["messages"][1]["images"]


def test_ollama_unreachable_is_retryable(monkeypatch):
    import httpx

    def boom(*a, **k):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(LLMError) as exc:
        OllamaProvider(LLMSettings()).generate_json("S", "U", SCHEMA)
    assert exc.value.retryable
