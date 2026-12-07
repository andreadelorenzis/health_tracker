"""Claude through Claude Code (`claude -p`): command line, tool envelope, JSON answers, images, errors.
The process is faked: no Claude Code needed."""
import json
import subprocess

import pytest

from app import config
from app.agent import registry
from app.agent.providers import claude_code
from app.agent.providers.claude_code import ClaudeCodeProvider
from app.agent.types import Msg, ProviderError, ToolCall, ToolSpec
from app.food import model

TOOL = ToolSpec("search_food_db", "Cerca un alimento", {"type": "object", "properties": {"food_name": {"type": "string"}}})


class FakeClaude:
    """Stands in for subprocess.run: records the call and answers with a stream-json "result" event."""

    def __init__(self, monkeypatch, result: dict | None = None, stdout: str | None = None, stderr: str = ""):
        self.calls = []
        self.result, self.stdout, self.stderr = result, stdout, stderr
        monkeypatch.setattr(claude_code, "binary", lambda: "claude")
        monkeypatch.setattr(subprocess, "run", self)

    def __call__(self, args, input, cwd, env, **kw):
        system = None
        if "--system-prompt-file" in args:
            with open(args[args.index("--system-prompt-file") + 1], encoding="utf-8") as f:
                system = f.read()
        self.calls.append({"args": args, "input": json.loads(input), "env": env, "system": system})
        out = self.stdout if self.stdout is not None else "\n".join([
            json.dumps({"type": "system", "subtype": "init"}),
            json.dumps({"type": "result", "subtype": "success", "is_error": False,
                        "usage": {"input_tokens": 3, "cache_read_input_tokens": 100, "output_tokens": 20},
                        **(self.result or {})})])
        return subprocess.CompletedProcess(args, 0, out, self.stderr)

    def arg(self, name):
        a = self.calls[-1]["args"]
        return a[a.index(name) + 1]


def test_tool_calls_come_from_the_envelope(monkeypatch):
    fake = FakeClaude(monkeypatch, {"structured_output": {
        "text": "", "tool_calls": [{"name": "search_food_db", "arguments": {"food_name": "pasta"}},
                                   {"name": "search_food_db", "arguments": "rotto"}]}})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    turn = ClaudeCodeProvider("sonnet").complete("Sei un nutrizionista.", [Msg(role="user", text="100 g di pasta")],
                                                 [TOOL])
    assert [(c.name, c.args) for c in turn.tool_calls] == [("search_food_db", {"food_name": "pasta"}),
                                                           ("search_food_db", {})]
    assert len({c.id for c in turn.tool_calls}) == 2 and turn.usage == {"input": 103, "output": 20}
    call = fake.calls[-1]
    # a plain model: no built-in tools, settings or MCP, our prompt with the tools, and the subscription
    assert fake.arg("--tools") == "" and fake.arg("--setting-sources") == "" and "--strict-mcp-config" in call["args"]
    assert fake.arg("--model") == "sonnet" and "ANTHROPIC_API_KEY" not in call["env"]
    assert call["system"].startswith("Sei un nutrizionista.") and "## search_food_db" in call["system"]
    schema = json.loads(fake.arg("--json-schema"))
    assert schema["properties"]["tool_calls"]["items"]["properties"]["name"]["enum"] == ["search_food_db"]
    assert call["input"]["message"]["content"] == [{"type": "text", "text": "100 g di pasta"}]


def test_history_with_tool_results_goes_in_one_message(monkeypatch):
    fake = FakeClaude(monkeypatch, {"structured_output": {"text": "Sono 359 kcal.", "tool_calls": []}})
    history = [Msg(role="user", text="Calorie della pasta?"),
               Msg(role="assistant", tool_calls=[ToolCall(id="cc_1", name="search_food_db", args={"food_name": "pasta"})]),
               Msg(role="tool", tool_call_id="cc_1", name="search_food_db", result={"kcal_100g": 359})]
    turn = ClaudeCodeProvider("opus", effort="low").complete("sys", history, [TOOL])
    assert turn.text == "Sono 359 kcal." and turn.tool_calls == []
    text = fake.calls[-1]["input"]["message"]["content"][0]["text"]
    assert "<user>\nCalorie della pasta?\n</user>" in text
    assert '<tool_call id="cc_1" name="search_food_db">{"food_name": "pasta"}</tool_call>' in text
    assert '<tool_result id="cc_1" name="search_food_db">{"kcal_100g": 359}</tool_result>' in text
    assert fake.arg("--effort") == "low"


def test_json_answer_and_plain_text_without_tools(monkeypatch):
    fake = FakeClaude(monkeypatch, {"structured_output": {"foods": [{"name": "uova"}]}, "result": "ignorato"})
    sch = {"type": "object", "properties": {"foods": {"type": "array"}}}
    turn = ClaudeCodeProvider("sonnet").complete("sys", [Msg(role="user", text="2 uova")], [], schema=sch)
    assert json.loads(turn.text) == {"foods": [{"name": "uova"}]} and json.loads(fake.arg("--json-schema")) == sch
    fake.result = {"result": "  Ciao!  "}
    assert ClaudeCodeProvider("sonnet").complete("sys", [Msg(role="user", text="ciao")], []).text == "Ciao!"
    assert "--json-schema" not in fake.calls[-1]["args"]


def test_image_goes_as_a_content_block(monkeypatch):
    fake = FakeClaude(monkeypatch, {"result": "150 g di pizza"})
    assert ClaudeCodeProvider("sonnet").describe_image(b"\xff\xd8", "image/jpeg", "Descrivi") == "150 g di pizza"
    image, text = fake.calls[-1]["input"]["message"]["content"]
    assert image == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "/9g="}}
    assert text == {"type": "text", "text": "Descrivi"}


@pytest.mark.parametrize("result,stdout,stderr,status", [
    ({"is_error": True, "subtype": "success", "result": "Claude AI usage limit reached|1765000000"}, None, "", 429),
    ({"is_error": True, "subtype": "success", "result": "API Error: 529 Overloaded"}, None, "", 529),
    ({"is_error": True, "subtype": "success", "result": "Invalid API key · Please run /login"}, None, "", 0),
    (None, "", "error: unknown option", 0),
])
def test_errors(monkeypatch, result, stdout, stderr, status):
    FakeClaude(monkeypatch, result, stdout, stderr)
    with pytest.raises(ProviderError) as e:
        ClaudeCodeProvider("sonnet").complete("sys", [Msg(role="user", text="x")], [])
    assert e.value.status == status


def test_registry_and_auth(monkeypatch):
    monkeypatch.setattr(config, "AGENT_MODELS_FILE", config.DATA_DIR / "assente.json")
    monkeypatch.setattr(claude_code, "binary", lambda: None)
    entry = next(m for m in registry.load_models() if m.provider == "claude_code")
    assert "non è installato" in entry.problem()
    monkeypatch.setattr(claude_code, "binary", lambda: "claude")
    monkeypatch.setattr(claude_code.sys, "platform", "linux")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config.DATA_DIR / "nessuna-config"))
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    assert "CLAUDE_CODE_OAUTH_TOKEN" in entry.problem()
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "tok")
    assert entry.problem() is None
    assert isinstance(registry.get_provider(entry), ClaudeCodeProvider)


def test_settings_choose_the_model_for_everything_and_the_photo_model_apart(client, tmp_path, monkeypatch):
    path = tmp_path / "agent_models.json"
    path.write_text(json.dumps([
        {"id": "gemini", "label": "Gemini", "provider": "gemini", "model": "gemini-3.5-flash-lite"},
        {"id": "cc", "label": "Claude (abbonamento)", "provider": "claude_code", "model": "sonnet"},
        {"id": "qwen", "label": "Qwen", "provider": "openai_compat", "model": "q", "base_url": "http://x/v1"}]),
        encoding="utf-8")
    monkeypatch.setattr(config, "AGENT_MODELS_FILE", path)
    monkeypatch.setattr(config, "FOOD_MODEL_ID", "qwen")
    monkeypatch.setattr(config, "COACH_MODEL_ID", "qwen")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "tok")
    monkeypatch.setattr(claude_code, "binary", lambda: "claude")
    monkeypatch.setattr("app.food.db_ready", lambda: True)
    # nothing chosen yet: the .env values, photos with Gemini
    assert model.entry().id == "qwen" and model.photo_entry().id == "gemini"
    state = client.get("/api/ai-models").json()
    assert state["photo_model"] == "gemini" and [m["id"] for m in state["photo_models"]] == ["gemini", "cc"]
    # the model of Settings beats FOOD_MODEL_ID and COACH_MODEL_ID, and is the assistant's default
    r = client.put("/api/ai-models", json={"model": "cc"})
    assert r.json()["model"] == "cc" and r.json()["photo_model"] == "gemini"
    from app import coach
    assert model.entry().id == "cc" and coach._model().id == "cc"
    assert client.get("/api/agent/models").json()["default"] == "cc"
    # photos stay with Gemini while the meals go to Claude
    seen = []
    monkeypatch.setattr(model, "_gemini_media", lambda data, mime, prompt, entry=None: seen.append(entry.id) or "1 mela")
    files = {"file": ("p.jpg", b"\xff\xd8jpeg", "image/jpeg")}
    assert client.post("/api/food/photo", files=files).json() == {"text": "1 mela"} and seen == ["gemini"]
    # photos with Claude
    fake = FakeClaude(monkeypatch, {"result": "ieri sera 150 g di pizza margherita,\n 1 birra"})
    assert client.put("/api/ai-models", json={"photo_model": "cc"}).json()["photo_model"] == "cc"
    r = client.post("/api/food/photo", files=files, data={"note": "ieri sera"})
    assert r.json() == {"text": "ieri sera 150 g di pizza margherita, 1 birra"} and seen == ["gemini"]
    image, text = fake.calls[-1]["input"]["message"]["content"]
    assert image["source"]["media_type"] == "image/jpeg" and "«ieri sera»" in text["text"]
    heic = client.post("/api/food/photo", files={"file": ("p.heic", b"x", "image/heic")})
    assert heic.status_code == 502 and "non supportato" in heic.json()["detail"]
    # a model that does not read images cannot describe photos; unknown ids are refused
    assert client.put("/api/ai-models", json={"photo_model": "qwen"}).status_code >= 400
    assert client.put("/api/ai-models", json={"model": "nessuno"}).status_code >= 400
    assert client.get("/api/ai-models").json()["photo_model"] == "cc"
