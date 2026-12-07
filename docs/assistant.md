# AI assistant, reports and MCP

The **Assistente** button at the bottom right of every page opens a chat with your data. It keeps the conversation while you move between pages.

- **Questions** are answered with tools: activities, run summaries, records, sleep, metrics, meals, daily totals, gym progress, food search, and `query_sql` for anything else. Each answer shows the steps taken and the tokens used.
- **Edits** (meals, catalog, activities, gym programs and workouts, measurements, goals, modules) appear as a card with a preview: **nothing happens until you press Confirm**, and every confirmed edit can be undone.
- **Safety**: `query_sql` runs on a read-only SQLite connection, one SELECT at a time, no `ATTACH`/`PRAGMA`/extensions, 3 s timeout, 200 rows max. Write tools touch one record per call, at most 5 per message, validated with the same limits as the API. On confirm the server runs the arguments it stored (the ones shown in the card), not anything sent by the browser. Every edit is logged in `agentaction` with the previous state.
- **Privacy**: questions and the data read by tools go to the model provider.

## Models
**Settings → Assistente IA** picks, for every device:
- **Modello**: the model for everything (assistant, meal analysis, weekly reports, food groups and fibre). The picker in the assistant panel changes the same setting.
- **Modello per le foto dei pasti**: only for describing meal photos, then the analysis goes on with the model above. Gemini (the free tier reads photos well) or Claude through Claude Code.

Until you choose, the `.env` values apply as described below (`FOOD_MODEL_ID`, `COACH_MODEL_ID`, Gemini for the photos).

Out of the box: Gemini (`GEMINI_API_KEY`, model `AGENT_MODEL`), **Claude Opus 5.5** and **Claude Sonnet 5.5** (`ANTHROPIC_API_KEY`). Models without a key show as unavailable. To choose others, create `data/agent_models.json`:

```json
[
  {"id": "gemini", "label": "Gemini Flash Lite", "provider": "gemini", "model": "gemini-3.5-flash-lite",
   "api_key_env": "GEMINI_API_KEY"},
  {"id": "claude", "label": "Claude Sonnet 5.5", "provider": "anthropic", "model": "claude-sonnet-5-5",
   "api_key_env": "ANTHROPIC_API_KEY", "options": {"max_tokens": 8000}}
]
```

- `api_key_env`: the **name** of the `.env` variable holding the key; keys never go in the JSON.
- `allow_write: false`: the model gets no write tools. `tool_set: "simple"`: no SQL, only specific tools (for small models).
- `options`: provider parameters (`temperature`, `max_tokens`, `thinking`, `timeout`). The Anthropic provider uses prompt caching.

## Claude with your subscription (Claude Code)
If you have a Claude Pro or Max subscription you can use it instead of an API key: the server runs [Claude Code](https://code.claude.com) in headless mode (`claude -p`) as a plain model, with no tools of its own, no settings and no MCP servers. The assistant's tools, the confirmation cards and the meal analysis work as with the other providers.

1. In `.env`: `INSTALL_CLAUDE_CODE=true`, then `docker compose up -d --build` (the image grows by about 200 MB).
2. On a computer where Claude Code is logged in with your account, run `claude setup-token` and put the token in `CLAUDE_CODE_OAUTH_TOKEN`; restart the container.
3. Pick **Claude Opus (abbonamento)** or **Claude Sonnet (abbonamento)** in Settings. With your own `agent_models.json`, add an entry such as `{"id": "claude-code-sonnet", "label": "Claude Sonnet (abbonamento)", "provider": "claude_code", "model": "sonnet"}`; `model` takes an alias (`opus`, `sonnet`, `haiku`) or a full model name, `options` may hold `{"effort": "low"}`.

It can also describe meal photos (Settings → Modello per le foto dei pasti). Voice notes still need Gemini or a transcription server.

Each step of the assistant starts a new Claude Code process, so answers take a few seconds longer than through the API, and the usage counts toward your subscription limits. `ANTHROPIC_API_KEY` is never passed to Claude Code, so it does not bill the API. This is for your own server with your own subscription: check Anthropic's usage policy before offering it to other people.

## Local models and other providers
The `openai_compat` provider talks to any OpenAI-compatible server: Ollama, LM Studio, llama.cpp, vLLM, DeepSeek, OpenAI, OpenRouter.

```json
{"id": "qwen", "label": "Qwen3 (Ollama)", "provider": "openai_compat", "model": "qwen3:1.7b",
 "base_url": "http://host.docker.internal:11434/v1", "allow_write": false, "tool_set": "simple",
 "options": {"timeout": 300}}
```

From the container the host is `host.docker.internal`; on Linux, Ollama must listen on all interfaces (`OLLAMA_HOST=0.0.0.0`). Small models answer simple questions well but get SQL and edits wrong easily: give them `tool_set: "simple"` and `allow_write: false`.

### Meals with another model
Unless a model is chosen in Settings, meal analysis, the split into meals, food groups and fibre estimates use Gemini `FOOD_LLM_MODEL`. To use any model of `agent_models.json` instead (Claude, or a local model on Ollama), put its `id` in `FOOD_MODEL_ID`. The model must handle tool calls and JSON output: on a 12 GB GPU, `qwen3-vl:8b` is a good start (try it on your usual meals before relying on it).

Voice notes are transcribed by Gemini unless `TRANSCRIBE_BASE_URL` points to an OpenAI-compatible transcription server, e.g. [Speaches](https://speaches.ai) running faster-whisper (`TRANSCRIBE_MODEL=Systran/faster-whisper-small`; `medium` is more accurate).

## Weekly reports
Every week the assistant writes a **coach report** (running, other training, recovery, three tips) and a **nutrition report** (score, calories and macros against goals, weakest and strongest components, supplements, three tips), using read-only tools. They appear on the dashboard and in Meals → Analysis. The server is not always on, so they are written at the first start after Monday 06:00, then checked hourly. `COACH_MODEL_ID` picks the model; `COACH_AUTO=false` and `NUTRITION_REPORT_AUTO=false` turn them off.

## MCP server
`http://<pc-ip>:8090/mcp` is a **read-only** [MCP](https://modelcontextprotocol.io) server with the assistant's read tools, for clients like Claude Code, Claude Desktop or LM Studio.

1. Set `MCP_TOKEN` in `.env` (different from `INGEST_TOKEN`) and restart. Without it the MCP server is off.
2. Register it: `claude mcp add --transport http health http://<pc-ip>:8090/mcp --header "Authorization: Bearer <MCP_TOKEN>"`, or in `mcp.json`: `{"mcpServers": {"health": {"url": "http://<pc-ip>:8090/mcp", "headers": {"Authorization": "Bearer <MCP_TOKEN>"}}}}` (for clients that only run local servers: `npx mcp-remote http://<pc-ip>:8090/mcp --header "Authorization: Bearer <MCP_TOKEN>"`).

With `MCP_PROPOSALS=true` the MCP also exposes write tools, but **calling them changes nothing**: they create pending proposals that you approve or reject in the dashboard (at most `MCP_PROPOSALS_MAX`). No MCP tool can approve.
