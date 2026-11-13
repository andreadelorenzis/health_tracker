"""Adapter OpenAI-compatibile, con un server finto (httpx.MockTransport): nessuna rete."""
import json

import httpx
import pytest

from app.agent import registry
from app.agent.providers.openai_compat import OpenAICompatProvider
from app.agent.types import Msg, ProviderError, ToolCall, ToolSpec

SPEC = [ToolSpec("list_activities", "Elenco attività", {"type": "object", "properties": {"limit": {"type": "integer"}}})]


def provider(handler, **kw):
    seen = []

    def wrapped(request: httpx.Request):
        seen.append(request)
        return handler(request)
    p = OpenAICompatProvider(model="qwen", base_url="http://ollama:11434/v1/", transport=httpx.MockTransport(wrapped), **kw)
    return p, seen


def reply(message, usage=None):
    return httpx.Response(200, json={"choices": [{"message": message}], "usage": usage or {}})


def test_request_format_and_tool_call_roundtrip():
    p, seen = provider(lambda r: reply(
        {"content": "", "tool_calls": [{"id": "call_1", "type": "function",
                                        "function": {"name": "list_activities", "arguments": "{\"limit\": 3}"}}]},
        {"prompt_tokens": 12, "completion_tokens": 4}), api_key="sk-x", temperature=0.1)
    history = [
        Msg(role="user", text="ciao"),
        Msg(role="assistant", tool_calls=[ToolCall(id="c0", name="now", args={})]),
        Msg(role="tool", tool_call_id="c0", name="now", result={"now": "2026-11-13T02:00"}),
    ]
    turn = p.complete("sei un assistente", history, SPEC)

    req = seen[0]
    assert str(req.url) == "http://ollama:11434/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer sk-x"
    body = json.loads(req.content)
    assert body["model"] == "qwen" and body["temperature"] == 0.1
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "tool"]
    assert body["messages"][2]["tool_calls"][0]["function"] == {"name": "now", "arguments": "{}"}
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "c0", "content": '{"now": "2026-11-13T02:00"}'}
    assert body["tools"][0]["function"]["name"] == "list_activities"

    assert turn.tool_calls[0].id == "call_1" and turn.tool_calls[0].args == {"limit": 3}
    assert turn.usage == {"input": 12, "output": 4}


def test_no_key_no_header_and_arguments_as_object():
    p, seen = provider(lambda r: reply({"content": None, "tool_calls": [
        {"function": {"name": "list_activities", "arguments": {"limit": 1}}}]}))
    turn = p.complete("s", [Msg(role="user", text="x")], SPEC)
    assert "authorization" not in seen[0].headers
    assert turn.tool_calls[0].args == {"limit": 1} and turn.tool_calls[0].id          # id generato


@pytest.mark.parametrize("content,expected", [
    ("<think>devo contare</think>\nHai corso 5 km.", "Hai corso 5 km."),
    ("ragiono ancora</think>Risposta", "Risposta"),
    ("Senza ragionamento", "Senza ragionamento"),
])
def test_think_blocks_are_removed(content, expected):
    p, _ = provider(lambda r: reply({"content": content}))
    assert p.complete("s", [Msg(role="user", text="x")], []).text == expected


def test_invalid_json_arguments_are_flagged_not_raised():
    p, _ = provider(lambda r: reply({"content": "", "tool_calls": [
        {"id": "a", "function": {"name": "list_activities", "arguments": "{limit: "}}]}))
    call = p.complete("s", [Msg(role="user", text="x")], SPEC).tool_calls[0]
    assert call.args == {} and "JSON valido" in call.meta["args_error"]


def test_http_and_network_errors_become_provider_errors():
    p, _ = provider(lambda r: httpx.Response(400, json={"error": {"message": "model does not support tools"}}))
    with pytest.raises(ProviderError, match="does not support tools"):
        p.complete("s", [Msg(role="user", text="x")], SPEC)

    def down(request):
        raise httpx.ConnectError("connection refused")
    p, _ = provider(down)
    with pytest.raises(ProviderError, match="non raggiungibile"):
        p.complete("s", [Msg(role="user", text="x")], [])


def test_registry_entry_needs_base_url():
    entry = registry.ModelEntry(id="local", label="Locale", provider="openai_compat", model="qwen3:1.7b")
    assert "base_url" in entry.problem()
    entry.base_url = "http://localhost:11434/v1"
    assert entry.problem() is None                       # la chiave è facoltativa
    assert isinstance(registry.get_provider(entry), OpenAICompatProvider)
