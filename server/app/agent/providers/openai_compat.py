"""Adapter for "OpenAI-compatible" APIs (Chat Completions with tools).

Covers Ollama, LM Studio, llama.cpp server, vLLM, DeepSeek, OpenAI, OpenRouter: only
`base_url` (e.g. http://host.docker.internal:11434/v1) and the key, which is optional, change.
"""
import json
import re
import uuid

import httpx

from ..types import Msg, ProviderError, ToolCall, ToolSpec, Turn

# "reasoning" models sometimes leave the reasoning in the text
_THINK = re.compile(r"<think>.*?</think>|^.*?</think>", re.S)


class OpenAICompatProvider:
    # Ollama and others do not always honor response_format together with tools: schema only in the final call
    schema_with_tools = False

    def __init__(self, model: str, base_url: str, api_key: str = "", timeout: float = 120.0,
                 transport: httpx.BaseTransport | None = None, **options):
        self.model = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.options = options                    # passed as they are in the body (temperature, ...)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = httpx.Client(timeout=timeout, headers=headers, transport=transport)

    # ---------- neutral format -> Chat Completions ----------

    @staticmethod
    def _messages(system: str, messages: list[Msg]) -> list[dict]:
        out = [{"role": "system", "content": system}]
        for m in messages:
            if m.role == "user":
                out.append({"role": "user", "content": m.text})
            elif m.role == "assistant":
                msg = {"role": "assistant", "content": m.text or ""}
                if m.tool_calls:
                    msg["tool_calls"] = [
                        {"id": c.id, "type": "function",
                         "function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}}
                        for c in m.tool_calls]
                out.append(msg)
            elif m.role == "tool":
                out.append({"role": "tool", "tool_call_id": m.tool_call_id,
                            "content": json.dumps(m.result, ensure_ascii=False, default=str)})
        return out

    def complete(self, system: str, messages: list[Msg], tools: list[ToolSpec], schema: dict | None = None) -> Turn:
        body = {"model": self.model, "messages": self._messages(system, messages), **self.options}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "output", "schema": schema}}
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t.name, "description": t.description, "parameters": t.parameters}} for t in tools]
        try:
            resp = self.client.post(self.url, json=body)
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.model}: server non raggiungibile su {self.url} ({e})", status=None) from e
        if resp.status_code >= 400:
            raise ProviderError(f"{self.model}: errore {resp.status_code} — {self._error_text(resp)}",
                                status=resp.status_code)
        try:
            data = resp.json()
            message = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise ProviderError(f"{self.model}: risposta non valida dal server") from e

        turn = Turn(text=_THINK.sub("", message.get("content") or "").strip())
        for c in message.get("tool_calls") or []:
            fn = c.get("function") or {}
            args, meta = fn.get("arguments"), {}
            if isinstance(args, str):
                try:
                    args = json.loads(args) if args.strip() else {}
                except ValueError:
                    # the loop returns the error to the model instead of running the tool
                    meta["args_error"] = f"Argomenti non in JSON valido: {args[:200]}"
                    args = {}
            if not isinstance(args, dict):
                meta["args_error"] = "Gli argomenti devono essere un oggetto JSON"
                args = {}
            turn.tool_calls.append(ToolCall(id=c.get("id") or uuid.uuid4().hex[:12], name=fn.get("name") or "",
                                            args=args, meta=meta))
        usage = data.get("usage") or {}
        if usage:
            turn.usage = {"input": usage.get("prompt_tokens") or 0, "output": usage.get("completion_tokens") or 0}
        return turn

    @staticmethod
    def _error_text(resp: httpx.Response) -> str:
        try:
            err = resp.json().get("error")
            return (err.get("message") if isinstance(err, dict) else str(err)) or resp.text[:300]
        except (ValueError, AttributeError):
            return resp.text[:300]
