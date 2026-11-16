"""Adapter Claude, con un server finto (httpx.MockTransport): nessuna rete."""
import json

import httpx
import pytest

from app.agent import registry
from app.agent.providers.anthropic import AnthropicProvider
from app.agent.types import Msg, ProviderError, ToolCall, ToolSpec

TOOLS = [ToolSpec("list_meals", "Elenca i pasti", {"type": "object", "properties": {"limit": {"type": "integer"}}})]


def provider(responses, seen, **kw):
    responses = list(responses)

    def handler(request: httpx.Request):
        seen.append({"headers": request.headers, "body": json.loads(request.content)})
        status, body = responses.pop(0)
        return httpx.Response(status, json=body, headers={"retry-after": "0"})
    return AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test", transport=httpx.MockTransport(handler), **kw)


def ok(content, stop="end_turn"):
    return 200, {"content": content, "stop_reason": stop,
                 "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 5}}


def test_tool_call_round_trip():
    seen = []
    p = provider([ok([{"type": "text", "text": "Controllo."},
                      {"type": "tool_use", "id": "toolu_1", "name": "list_meals", "input": {"limit": 3}}], "tool_use")], seen)
    turn = p.complete("sistema", [Msg(role="user", text="cosa ho mangiato?")], TOOLS)
    assert turn.text == "Controllo." and turn.tool_calls[0].name == "list_meals" and turn.tool_calls[0].args == {"limit": 3}
    assert turn.usage == {"input": 100, "output": 5}
    req = seen[0]
    assert req["headers"]["x-api-key"] == "sk-test" and req["headers"]["anthropic-version"]
    body = req["body"]
    assert body["model"] == "claude-sonnet-5-5" and body["system"][0]["text"] == "sistema"
    assert body["tools"][0]["input_schema"]["properties"]["limit"] == {"type": "integer"}
    assert body["tools"][-1]["cache_control"] and body["messages"][-1]["content"][-1]["cache_control"]


def test_history_groups_tool_results_and_sanitizes_ids():
    seen = []
    p = provider([ok([{"type": "text", "text": "Fatto"}])], seen)
    history = [
        Msg(role="user", text="due cose"),
        Msg(role="assistant", tool_calls=[ToolCall("a:1", "list_meals", {}), ToolCall("b/2", "list_meals", {"limit": 1})]),
        Msg(role="tool", tool_call_id="a:1", name="list_meals", result={"meals": []}),
        Msg(role="tool", tool_call_id="b/2", name="list_meals", result={"error": "boh"}),
    ]
    p.complete("s", history, TOOLS)
    msgs = seen[0]["body"]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert [b["id"] for b in msgs[1]["content"]] == ["a_1", "b_2"]
    results = msgs[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["a_1", "b_2"]
    assert results[1]["is_error"] is True and "is_error" not in results[0]


def test_thinking_blocks_are_sent_back_to_the_same_model():
    seen = []
    thinking = {"type": "thinking", "thinking": "...", "signature": "sig"}
    p = provider([ok([thinking, {"type": "tool_use", "id": "t1", "name": "list_meals", "input": {}}], "tool_use"),
                  ok([{"type": "text", "text": "ok"}])], seen, thinking={"type": "adaptive"})
    turn = p.complete("s", [Msg(role="user", text="ciao")], TOOLS)
    assert seen[0]["body"]["thinking"] == {"type": "adaptive"}
    history = [Msg(role="user", text="ciao"), Msg(role="assistant", tool_calls=turn.tool_calls, meta=turn.meta),
               Msg(role="tool", tool_call_id="t1", name="list_meals", result={})]
    p.complete("s", history, TOOLS)
    assert seen[1]["body"]["messages"][1]["content"][0] == thinking


def test_retries_overload_then_reports_errors():
    seen = []
    p = provider([(529, {"error": {"message": "Overloaded"}}), ok([{"type": "text", "text": "eccomi"}])], seen)
    assert p.complete("s", [Msg(role="user", text="x")], []).text == "eccomi" and len(seen) == 2

    p = provider([(401, {"error": {"type": "authentication_error", "message": "invalid x-api-key"}})], [])
    with pytest.raises(ProviderError, match="401.*invalid x-api-key"):
        p.complete("s", [Msg(role="user", text="x")], [])


def test_max_tokens_is_reported():
    p = provider([ok([], "max_tokens")], [])
    assert p.complete("s", [Msg(role="user", text="x")], []).meta["finish_reason"] == "max_tokens"


def test_registry_lists_claude_and_needs_the_key(monkeypatch, tmp_path):
    monkeypatch.setattr(registry.config, "AGENT_MODELS_FILE", tmp_path / "missing.json")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    claude = next(m for m in registry.load_models() if m.provider == "anthropic")
    assert claude.problem() == "manca ANTHROPIC_API_KEY nel file .env"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert claude.problem() is None
    assert isinstance(registry.get_provider(claude), AnthropicProvider)
