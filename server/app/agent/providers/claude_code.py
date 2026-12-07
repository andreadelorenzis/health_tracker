"""Claude through Claude Code in headless mode (`claude -p`), with the user's Claude subscription instead of an API key.

Claude Code is an agent with its own tools; here it is used as a plain model: no built-in tools, no settings,
no MCP servers, our system prompt in place of its own. Our tools are described in the system prompt and the
answer is forced by --json-schema into {"text", "tool_calls"}: the loop keeps running the tools and asking for
confirmations as with the other providers. Each call is a new process with the whole conversation as one
message (Claude Code caches the unchanged system prompt).

Authentication: CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`) or the login of Claude Code on the machine.
ANTHROPIC_API_KEY is removed from the environment of the process, otherwise Claude Code would bill the API.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from ..types import Msg, ProviderError, ToolCall, ToolSpec, Turn

TIMEOUT = 300

PROTOCOL = """

# Tools
You can call these tools. To call them, list them in "tool_calls" (several at once if they are independent);
their results arrive in the next message. When you have everything you need, answer the user in "text" with
"tool_calls" empty. Do not write in "text" what you are about to do while you call tools.

{tools}"""


def binary() -> str | None:
    return shutil.which("claude")


def auth_problem() -> str | None:
    if not binary():
        return "Claude Code non è installato (nel container: INSTALL_CLAUDE_CODE=true e ricostruire l'immagine)"
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return None
    config_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if (config_dir / ".credentials.json").exists() or sys.platform in ("win32", "darwin"):
        return None      # logged in on this machine (Windows and macOS keep the login in the system keychain)
    return "manca CLAUDE_CODE_OAUTH_TOKEN nel file .env (generalo con `claude setup-token`)"


def _tools_text(tools: list[ToolSpec]) -> str:
    return "\n\n".join(f"## {t.name}\n{t.description}\nParameters (JSON Schema): "
                       f"{json.dumps(t.parameters, ensure_ascii=False)}" for t in tools)


def _envelope(tools: list[ToolSpec]) -> dict:
    return {"type": "object", "required": ["text", "tool_calls"], "additionalProperties": False, "properties": {
        "text": {"type": "string"},
        "tool_calls": {"type": "array", "items": {
            "type": "object", "required": ["name", "arguments"], "additionalProperties": False, "properties": {
                "name": {"type": "string", "enum": [t.name for t in tools]},
                "arguments": {"type": "object"}}}}}}


def _transcript(messages: list[Msg]) -> str:
    """The conversation as one message: Claude Code takes a single user message per process."""
    if len(messages) == 1 and messages[0].role == "user":
        return messages[0].text
    parts = []
    for m in messages:
        if m.role == "user":
            parts.append(f"<user>\n{m.text}\n</user>")
        elif m.role == "assistant":
            if m.text:
                parts.append(f"<assistant>\n{m.text}\n</assistant>")
            for c in m.tool_calls:
                parts.append(f'<tool_call id="{c.id}" name="{c.name}">{json.dumps(c.args, ensure_ascii=False)}'
                             "</tool_call>")
        elif m.role == "tool":
            result = json.dumps(m.result, ensure_ascii=False, default=str)
            parts.append(f'<tool_result id="{m.tool_call_id}" name="{m.name}">{result}</tool_result>')
    return ("This is the conversation so far; your earlier turns are <assistant> and <tool_call>.\n\n"
            + "\n".join(parts) + "\n\nContinue the conversation with your next turn.")


def _error_status(text: str) -> int:
    t = text.lower()
    if "rate limit" in t or "usage limit" in t or "limit reached" in t or " 429" in t:
        return 429
    if "overloaded" in t or " 529" in t:
        return 529
    if " 500" in t or " 502" in t or " 503" in t:
        return 503
    return 0


class ClaudeCodeProvider:
    schema_with_tools = False      # the envelope already takes the schema: the final JSON comes in a call without tools

    def __init__(self, model: str, effort: str | None = None, **_):
        self.model = model
        self.effort = effort

    def _run(self, system: str, content: list[dict], schema: dict | None) -> dict:
        """One `claude -p` process; the final "result" event."""
        exe = binary()
        if not exe:
            raise ProviderError("Claude Code non è installato")
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        env.update(DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        msg = {"type": "user", "message": {"role": "user", "content": content}}
        # an empty working folder: no CLAUDE.md or project settings of whatever folder the server runs in
        with tempfile.TemporaryDirectory() as cwd:
            prompt_file = Path(cwd) / "system.txt"
            prompt_file.write_text(system, encoding="utf-8")
            args = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                    "--system-prompt-file", str(prompt_file), "--tools", "", "--strict-mcp-config",
                    "--setting-sources", "", "--no-session-persistence", "--model", self.model]
            if self.effort:
                args += ["--effort", self.effort]
            if schema is not None:
                args += ["--json-schema", json.dumps(schema, ensure_ascii=False)]
            try:
                proc = subprocess.run(args, input=json.dumps(msg, ensure_ascii=False) + "\n", capture_output=True,
                                      text=True, encoding="utf-8", cwd=cwd, env=env, timeout=TIMEOUT)
            except subprocess.TimeoutExpired as e:
                raise ProviderError(f"Claude Code: nessuna risposta in {TIMEOUT} s", status=None) from e
            except OSError as e:
                raise ProviderError(f"Claude Code non avviabile ({e})", status=None) from e
        result = None
        for line in proc.stdout.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict) and ev.get("type") == "result":
                result = ev
        if result is None:
            detail = (proc.stderr or proc.stdout or "").strip()[-500:] or f"uscita {proc.returncode}"
            raise ProviderError(f"Claude Code: {detail}", status=_error_status(detail))
        if result.get("is_error") or result.get("subtype") != "success":
            detail = str(result.get("result") or result.get("subtype") or "errore")[:500]
            raise ProviderError(f"Claude Code: {detail}", status=_error_status(detail))
        return result

    @staticmethod
    def _usage(result: dict) -> dict:
        u = result.get("usage") or {}
        return {"input": (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
                + (u.get("cache_creation_input_tokens") or 0),
                "output": u.get("output_tokens") or 0}

    def complete(self, system: str, messages: list[Msg], tools: list[ToolSpec], schema: dict | None = None) -> Turn:
        content = [{"type": "text", "text": _transcript(messages)}]
        if tools:
            result = self._run(system + PROTOCOL.format(tools=_tools_text(tools)), content, _envelope(tools))
            out = result.get("structured_output")
            if not isinstance(out, dict):
                raise ProviderError("Claude Code: risposta non valida")
            calls = [ToolCall(id=f"cc_{uuid.uuid4().hex[:12]}", name=c.get("name", ""),
                              args=c.get("arguments") if isinstance(c.get("arguments"), dict) else {})
                     for c in out.get("tool_calls") or [] if isinstance(c, dict)]
            return Turn(text=(out.get("text") or "").strip(), tool_calls=calls, usage=self._usage(result))
        result = self._run(system, content, schema)
        if schema is not None:
            out = result.get("structured_output")
            text = json.dumps(out, ensure_ascii=False) if out is not None else str(result.get("result") or "")
        else:
            text = str(result.get("result") or "")
        return Turn(text=text.strip(), usage=self._usage(result))

    def describe_image(self, image: bytes, mime_type: str, prompt: str, system: str = "") -> str:
        """One call on an image plus a prompt; the answer text."""
        content = [{"type": "image", "source": {"type": "base64", "media_type": mime_type or "image/jpeg",
                                                "data": base64.b64encode(image).decode()}},
                   {"type": "text", "text": prompt}]
        return str(self._run(system or "Rispondi in italiano.", content, None).get("result") or "").strip()
