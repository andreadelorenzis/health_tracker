"""MCP server: exposes the assistant's read tools to external clients (Claude Code, Claude Desktop, LM Studio...),
with the same names, descriptions and schemas.

- Streamable HTTP transport on /mcp, stateless: every request is independent.
- Dedicated MCP_TOKEN (different from INGEST_TOKEN); DASHBOARD_NO_TOKEN does not apply here.
- Write tools only with MCP_PROPOSALS on, and only as proposals: calling them saves a pending action,
  which is approved or rejected in the dashboard (agent/proposals.py). The MCP never writes to the database.
"""
import json
import secrets
from contextlib import asynccontextmanager

import anyio
from fastapi.encoders import jsonable_encoder
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from sqlmodel import Session

from . import config
from .agent import proposals
from .agent.tools import ToolError, allowed
from .db import get_engine
from .errors import ServiceError

MAX_RESULT_CHARS = 60_000

INSTRUCTIONS = (
    "Dati personali di salute dell'utente (Health Tracker): corse e altri allenamenti, palestra, sonno e altre "
    "metriche. I pasti non sono qui: sono in LibreMeal. Solo lettura. Distanze in metri, durate in secondi, date e orari locali "
    f"({config.LOCAL_TZ}). Preferisci i tool specifici; usa query_sql (dopo describe_schema) quando non bastano."
)
PROPOSALS_INSTRUCTIONS = (
    " I tool di scrittura non modificano i dati: creano una proposta che l'utente approva o rifiuta nella "
    "dashboard. Dopo averne creata una, digli che la trova nella dashboard; non dire che la modifica è fatta."
)
PROPOSAL_NOTE = "\n\nVia MCP crea solo una PROPOSTA in attesa: l'utente la approva o la rifiuta nella dashboard."


def instructions() -> str:
    text = INSTRUCTIONS + (PROPOSALS_INSTRUCTIONS if config.MCP_PROPOSALS else "")
    return text.replace("Solo lettura. ", "") if config.MCP_PROPOSALS else text


def read_tools():
    # the libremeal_* tools stay in the app: MCP clients talk to LibreMeal's own MCP server
    return [t for t in allowed("full", allow_write=False) if not t.name.startswith("libremeal_")]


def proposal_tools():
    return proposals.write_tools() if config.MCP_PROPOSALS else []


async def _list_tools(_ctx, _params) -> types.ListToolsResult:
    tools = [types.Tool(name=t.name, description=t.description, input_schema=t.schema,
                        annotations=types.ToolAnnotations(read_only_hint=True))
             for t in read_tools()]
    tools += [types.Tool(name=t.name, description=t.description + PROPOSAL_NOTE, input_schema=t.schema,
                         annotations=types.ToolAnnotations(read_only_hint=False, destructive_hint=False))
              for t in proposal_tools()]
    return types.ListToolsResult(tools=tools)


def _call(name: str, arguments: dict) -> tuple[str, bool]:
    """Runs a read tool in its own DB session. Returns (JSON text, is_error)."""
    tool = next((t for t in read_tools() if t.name == name), None)
    is_proposal = tool is None and any(t.name == name for t in proposal_tools())
    if tool is None and not is_proposal:
        return f"Tool '{name}' inesistente", True
    try:
        with Session(get_engine()) as session:
            if is_proposal:
                result = proposals.create(session, name, arguments)
            else:
                result = tool.fn(session, tool.validate(arguments))
            text = json.dumps(jsonable_encoder(result), ensure_ascii=False)
    except (ToolError, ServiceError) as e:
        return str(e), True
    except Exception as e:  # a bug in a tool must not bring the server down
        print(f"[mcp] errore in {name}: {e!r}", flush=True)
        return f"Errore interno del tool: {e}", True
    if len(text) > MAX_RESULT_CHARS:
        return ("Risultato troppo lungo: restringi l'intervallo di date o usa un limite più basso. Inizio:\n"
                + text[:MAX_RESULT_CHARS]), False
    return text, False


async def _call_tool(_ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
    text, is_error = await anyio.to_thread.run_sync(_call, params.name, params.arguments or {})
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=is_error)


async def _reply(send, status: int, detail: str):
    body = json.dumps({"detail": detail}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if status == 401:
        headers.append((b"www-authenticate", b"Bearer"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class McpEndpoint:
    """ASGI app mounted on /mcp: checks the token and passes the request to the SDK session manager."""

    def __init__(self):
        self.manager: StreamableHTTPSessionManager | None = None

    @asynccontextmanager
    async def lifespan(self):
        server = Server("health-tracker", version="1.0", instructions=instructions(),
                        on_list_tools=_list_tools, on_call_tool=_call_tool)
        # the SDK's DNS rebinding protection would reject LAN hosts: here the token protects
        self.manager = StreamableHTTPSessionManager(
            app=server, json_response=True, stateless=True,
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False))
        async with self.manager.run():
            try:
                yield
            finally:
                self.manager = None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        if not config.MCP_TOKEN:
            return await _reply(send, 503, "MCP_TOKEN non configurato sul server")
        auth = dict(scope.get("headers") or []).get(b"authorization", b"")
        if not secrets.compare_digest(auth, f"Bearer {config.MCP_TOKEN}".encode()):
            return await _reply(send, 401, "Token MCP non valido")
        if self.manager is None:
            return await _reply(send, 503, "Server MCP non avviato")
        await self.manager.handle_request(scope, receive, send)


endpoint = McpEndpoint()
