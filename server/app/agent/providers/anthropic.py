"""Claude adapter (Anthropic Messages API, manual tool use: the loop decides when to run the tools).

Direct calls with httpx, like the OpenAI-compatible adapter: no extra dependency.
Options from the registry (`options` in agent_models.json) passed as they are in the body, e.g.
{"max_tokens": 8000, "thinking": {"type": "adaptive"}}.
"""
import json
import re
import time
import uuid

import httpx

from ..types import Msg, ProviderError, ToolCall, ToolSpec, Turn

API_VERSION = "2023-06-01"
RETRY_STATUS = {429, 500, 502, 503, 504, 529}
_ID_OK = re.compile(r"[^a-zA-Z0-9_-]")
_CACHE = {"type": "ephemeral"}


def _tool_id(call_id: str | None) -> str:
    """Claude accepts only [a-zA-Z0-9_-] in ids (chats started with another model may have others)."""
    return _ID_OK.sub("_", call_id or "") or "call"


def _closed(schema):
    """Structured outputs want every object closed (additionalProperties: false)."""
    if isinstance(schema, dict):
        out = {k: _closed(v) for k, v in schema.items()}
        if out.get("type") == "object":
            out.setdefault("additionalProperties", False)
        return out
    if isinstance(schema, list):
        return [_closed(v) for v in schema]
    return schema


class AnthropicProvider:
    schema_with_tools = True

    def __init__(self, model: str, api_key: str, base_url: str | None = None, max_tokens: int = 8192,
                 timeout: float = 300.0, transport: httpx.BaseTransport | None = None, retries: int = 2, **options):
        self.model = model
        self.url = (base_url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
        self.max_tokens = max_tokens
        self.retries = retries
        self.options = options
        self.client = httpx.Client(timeout=timeout, transport=transport, headers={
            "x-api-key": api_key, "anthropic-version": API_VERSION, "content-type": "application/json"})

    # ---------- neutral format -> Messages API ----------

    def _messages(self, messages: list[Msg]) -> list[dict]:
        out: list[dict] = []

        def add(role: str, blocks: list[dict]):
            if not blocks:
                return
            # roles must alternate: consecutive tool results (and any text after them) in a single turn
            if out and out[-1]["role"] == role:
                out[-1]["content"].extend(blocks)
            else:
                out.append({"role": role, "content": blocks})

        for m in messages:
            if m.role == "user":
                add("user", [{"type": "text", "text": m.text or "…"}])
            elif m.role == "assistant":
                blocks = []
                # with thinking on, reasoning blocks must be returned together with the tool calls
                if m.meta.get("claude_model") == self.model:
                    blocks += m.meta.get("claude_thinking") or []
                if m.text:
                    blocks.append({"type": "text", "text": m.text})
                blocks += [{"type": "tool_use", "id": _tool_id(c.id), "name": c.name, "input": c.args or {}}
                           for c in m.tool_calls]
                add("assistant", blocks)
            elif m.role == "tool":
                block = {"type": "tool_result", "tool_use_id": _tool_id(m.tool_call_id),
                         "content": json.dumps(m.result, ensure_ascii=False, default=str)}
                if isinstance(m.result, dict) and "error" in m.result:
                    block["is_error"] = True
                add("user", [block])
        if out and out[0]["role"] != "user":          # the conversation must start from the user
            out.insert(0, {"role": "user", "content": [{"type": "text", "text": "…"}]})
        if out:                                       # conversation cache between one loop step and the next
            out[-1]["content"][-1] = {**out[-1]["content"][-1], "cache_control": _CACHE}
        return out

    def _body(self, system: str, messages: list[Msg], tools: list[ToolSpec], schema: dict | None = None) -> dict:
        body = {"model": self.model, "max_tokens": self.max_tokens,
                "system": [{"type": "text", "text": system, "cache_control": _CACHE}],
                "messages": self._messages(messages), **self.options}
        if schema:
            body["output_config"] = {**(body.get("output_config") or {}),
                                     "format": {"type": "json_schema", "schema": _closed(schema)}}
        if tools:
            body["tools"] = [{"name": t.name, "description": t.description,
                              "input_schema": {"type": "object", **t.parameters}} for t in tools]
            body["tools"][-1]["cache_control"] = _CACHE
        return body

    def _post(self, body: dict) -> dict:
        for attempt in range(self.retries + 1):
            try:
                resp = self.client.post(self.url, json=body)
            except httpx.HTTPError as e:
                if attempt < self.retries:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise ProviderError(f"Claude: API non raggiungibile ({e})", status=None) from e
            if resp.status_code in RETRY_STATUS and attempt < self.retries:
                try:
                    wait = min(float(resp.headers.get("retry-after", "")), 20)
                except ValueError:
                    wait = 2 * (attempt + 1)
                time.sleep(wait)
                continue
            if resp.status_code >= 400:
                raise ProviderError(f"Claude: errore {resp.status_code} — {self._error_text(resp)}",
                                    status=resp.status_code)
            try:
                return resp.json()
            except ValueError as e:
                raise ProviderError("Claude: risposta non valida") from e
        raise ProviderError("Claude: nessuna risposta")   # unreachable

    def complete(self, system: str, messages: list[Msg], tools: list[ToolSpec], schema: dict | None = None) -> Turn:
        data = self._post(self._body(system, messages, tools, schema))
        turn, texts, thinking = Turn(), [], []
        for b in data.get("content") or []:
            kind = b.get("type")
            if kind == "text":
                texts.append(b.get("text") or "")
            elif kind == "tool_use":
                args, meta = b.get("input"), {}
                if not isinstance(args, dict):
                    meta["args_error"] = "Gli argomenti devono essere un oggetto JSON"
                    args = {}
                turn.tool_calls.append(ToolCall(id=b.get("id") or uuid.uuid4().hex[:12], name=b.get("name") or "",
                                                args=args, meta=meta))
            elif kind in ("thinking", "redacted_thinking"):
                thinking.append(b)
        turn.text = "".join(texts).strip()
        if thinking:
            turn.meta.update(claude_thinking=thinking, claude_model=self.model)
        stop = data.get("stop_reason")
        if stop in ("max_tokens", "refusal") or (not texts and not turn.tool_calls and stop):
            turn.meta["finish_reason"] = stop
        if u := data.get("usage"):
            turn.usage = {"input": (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
                          + (u.get("cache_creation_input_tokens") or 0),
                          "output": u.get("output_tokens") or 0}
        return turn

    @staticmethod
    def _error_text(resp: httpx.Response) -> str:
        try:
            err = resp.json().get("error")
            return (err.get("message") if isinstance(err, dict) else str(err)) or resp.text[:300]
        except (ValueError, AttributeError):
            return resp.text[:300]
