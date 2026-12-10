"""Optional modules saved on the server: API, assistant and MCP tools."""
from app import config, modules
from app.agent.tools import TOOLS, allowed
from app.agent.types import Turn

from .test_agent import agent, call, chat, confirm  # noqa: F401  (fixtures and helpers)


def test_every_tool_has_a_module_or_is_always_on():
    loose = set(TOOLS) - set(modules.MODULE_OF) - modules.ALWAYS
    assert not loose, f"tool senza modulo: aggiungili a TOOL_MODULES o ALWAYS in app/modules.py: {loose}"
    # the food tools are commented out (meals in LibreMeal) but stay listed, for when they come back
    assert not (set(modules.MODULE_OF) - set(TOOLS) - set(modules.TOOL_MODULES["food"])), \
        "TOOL_MODULES nomina tool che non esistono"


def test_default_from_env_then_saved_choice(client, monkeypatch):
    assert client.get("/api/modules").json()["enabled"] == list(modules.MODULES)
    monkeypatch.setattr(config, "MODULES", "runs, food")
    assert client.get("/api/config").json()["modules"] == ["runs", "food"]

    out = client.put("/api/modules", json={"enabled": ["gym", "sleep"]}).json()
    assert out["enabled"] == ["gym", "sleep"] and {m["id"]: m["on"] for m in out["modules"]}["food"] is False
    assert client.get("/api/config").json()["modules"] == ["gym", "sleep"]            # the saved choice wins
    assert client.put("/api/modules", json={"enabled": ["boh"]}).status_code == 400
    assert client.put("/api/modules", json={"enabled": []}, headers={"Authorization": ""}).status_code == 401


def test_tools_of_disabled_modules_disappear(client):
    names = {t.name for t in allowed()}
    assert {"list_sleep", "gym_progress"} <= names
    client.put("/api/modules", json={"enabled": ["runs", "activities", "gym"]})
    names = {t.name for t in allowed()}
    assert "list_sleep" not in names and "add_sleep" not in names
    assert {"gym_progress", "running_summary", "query_sql", "set_modules"} <= names
    from app import mcp_server
    assert "sleep_summary" not in {t.name for t in mcp_server.read_tools()}


def test_agent_turns_modules_off_with_undo(client, agent):  # noqa: F811
    agent(call("set_modules", enabled=["runs", "activities", "gym", "food"]))
    ev = chat(client, "spegni il sonno")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    assert "Spegni: Sonno" in pending["details"]
    confirm(client, ev[0]["conversation_id"], pending["id"])
    assert "sleep" not in client.get("/api/modules").json()["enabled"]
    client.post(f"/api/agent/actions/{pending['id']}/undo")
    assert client.get("/api/modules").json()["enabled"] == list(modules.MODULES)

    agent(call("set_modules", enabled=list(modules.MODULES)), Turn(text="ok"))      # nothing to change
    ev = chat(client, "accendi tutto")
    assert not any(e["type"] == "pending" for e in ev)
