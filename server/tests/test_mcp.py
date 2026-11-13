"""Server MCP: solo tool di lettura, token dedicato."""
import json

import pytest

from app import config
from app.agent.tools import TOOLS

from .factories import make_run

TOKEN = "mcp-token"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


@pytest.fixture()
def mcp(client, monkeypatch):
    monkeypatch.setattr(config, "MCP_TOKEN", TOKEN)
    n = iter(range(1, 1000))

    def call(method, params=None, headers=HEADERS):
        body = {"jsonrpc": "2.0", "id": next(n), "method": method}
        if params is not None:
            body["params"] = params
        return client.post("/mcp", json=body, headers=headers)
    return call


INIT = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}


def test_initialize_and_list_only_read_tools(mcp):
    r = mcp("initialize", INIT)
    assert r.status_code == 200, r.text
    assert r.json()["result"]["serverInfo"]["name"] == "health-tracker"

    tools = mcp("tools/list").json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert {"list_activities", "query_sql", "daily_nutrition"} <= names
    assert names == {t.name for t in TOOLS.values() if t.kind == "read"}
    assert not names & {t.name for t in TOOLS.values() if t.kind == "write"}
    listed = next(t for t in tools if t["name"] == "list_activities")
    assert listed["inputSchema"]["properties"]["limit"]["type"] == "integer"
    assert listed["annotations"]["readOnlyHint"] is True


def test_call_tool_and_errors(client, mcp):
    client.post("/api/ingest/runs", json={"runs": [make_run()]})
    r = mcp("tools/call", {"name": "list_activities", "arguments": {"start": "2026-11-01"}}).json()["result"]
    assert not r.get("isError")
    data = json.loads(r["content"][0]["text"])
    assert data["count"] == 1 and data["activities"][0]["distance_m"] == 5000

    bad = mcp("tools/call", {"name": "list_activities", "arguments": {"limit": 99999}}).json()["result"]
    assert bad["isError"] and "Argomenti non validi" in bad["content"][0]["text"]

    # i tool di scrittura non esistono per l'MCP, e l'SQL resta in sola lettura
    write = mcp("tools/call", {"name": "delete_activity", "arguments": {"activity_id": 1}}).json()["result"]
    assert write["isError"] and "inesistente" in write["content"][0]["text"]
    sql = mcp("tools/call", {"name": "query_sql", "arguments": {"sql": "DELETE FROM run"}}).json()["result"]
    assert sql["isError"]
    assert len(client.get("/api/activities").json()["activities"]) == 1


def test_auth(client, mcp, monkeypatch):
    assert mcp("tools/list", headers={**HEADERS, "Authorization": "Bearer sbagliato"}).status_code == 401
    # il token della dashboard non vale per l'MCP, nemmeno con DASHBOARD_NO_TOKEN
    monkeypatch.setattr(config, "DASHBOARD_NO_TOKEN", True)
    assert mcp("tools/list", headers={**HEADERS, "Authorization": "Bearer test-token"}).status_code == 401
    assert mcp("tools/list", headers={**HEADERS, "Authorization": ""}).status_code == 401
    monkeypatch.setattr(config, "MCP_TOKEN", "")
    assert mcp("tools/list").status_code == 503
