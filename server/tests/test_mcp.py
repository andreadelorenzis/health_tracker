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


# ---------- proposte di modifica ----------

def test_proposals_off_by_default(mcp):
    assert config.MCP_PROPOSALS is False
    names = {t["name"] for t in mcp("tools/list").json()["result"]["tools"]}
    assert "delete_activity" not in names


def test_write_tool_creates_pending_proposal_only(client, mcp, monkeypatch):
    monkeypatch.setattr(config, "MCP_PROPOSALS", True)
    client.post("/api/ingest/runs", json={"runs": [make_run()]})
    run_id = client.get("/api/activities").json()["activities"][0]["id"]
    tools = {t["name"]: t for t in mcp("tools/list").json()["result"]["tools"]}
    assert tools["delete_activity"]["annotations"]["readOnlyHint"] is False
    assert "PROPOSTA" in tools["delete_activity"]["description"]

    r = mcp("tools/call", {"name": "delete_activity", "arguments": {"activity_id": run_id}}).json()["result"]
    assert not r.get("isError"), r
    out = json.loads(r["content"][0]["text"])
    assert out["status"] == "pending" and "Elimina" in out["title"]
    assert len(client.get("/api/activities").json()["activities"]) == 1          # niente è cambiato

    pending = client.get("/api/agent/proposals").json()["proposals"]
    assert [p["id"] for p in pending] == [out["proposal_id"]] and pending[0]["source"] == "mcp"
    # il token MCP non vale per la dashboard, e nessun tool MCP approva
    assert client.get("/api/agent/proposals", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 401
    assert client.post(f"/api/agent/proposals/{out['proposal_id']}", json={"approve": True},
                       headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 401

    a = client.post(f"/api/agent/proposals/{out['proposal_id']}", json={"approve": True}).json()
    assert a["status"] == "approved" and a["can_undo"]
    assert client.get("/api/activities").json()["activities"] == []
    assert client.get("/api/agent/proposals").json()["proposals"] == []
    assert client.post(f"/api/agent/proposals/{out['proposal_id']}", json={"approve": True}).status_code == 400
    client.post(f"/api/agent/actions/{a['id']}/undo")                           # annullabile come in chat
    assert len(client.get("/api/activities").json()["activities"]) == 1


def test_proposal_reject_and_limit(client, mcp, monkeypatch):
    monkeypatch.setattr(config, "MCP_PROPOSALS", True)
    monkeypatch.setattr(config, "MCP_PROPOSALS_MAX", 2)
    args = {"name": "Zinco", "kind": "supplement", "default_unit": "mg"}
    ids = []
    for _ in range(2):
        r = mcp("tools/call", {"name": "add_catalog_item", "arguments": args}).json()["result"]
        ids.append(json.loads(r["content"][0]["text"])["proposal_id"])
    third = mcp("tools/call", {"name": "add_catalog_item", "arguments": args}).json()["result"]
    assert third["isError"] and "in attesa" in third["content"][0]["text"]
    assert client.post(f"/api/agent/proposals/{ids[0]}", json={"approve": False}).json()["status"] == "rejected"
    assert not any(c["name"] == "Zinco" for c in client.get("/api/food/catalog").json()["items"])
    bad = mcp("tools/call", {"name": "add_catalog_item", "arguments": {"name": ""}}).json()["result"]
    assert bad["isError"] and "Argomenti non validi" in bad["content"][0]["text"]
