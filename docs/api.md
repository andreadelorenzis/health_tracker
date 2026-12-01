# API

Interactive docs at `http://<pc-ip>:8090/docs`. Writes need `Authorization: Bearer <INGEST_TOKEN>`.

| Method | Path | Notes |
|---|---|---|
| POST | `/api/ingest/runs`, `/api/ingest/sleep`, `/api/ingest/metrics` | Data from the phone app |
| GET | `/api/ingest/last-sync`, `/api/ingest/last-sync-data` | Last data received from a source |
| POST | `/api/import/samsung-export` | Upload a Samsung Health export ZIP |
| GET | `/api/activities?start=&end=&type=`, `/api/activities/types` | All activities |
| POST, PATCH, DELETE | `/api/activities[/{id}]` | Manual activity, change type/title, delete |
| GET | `/api/runs`, `/api/runs/{id}` | Runs; detail of any activity (HR, speed, GPS, splits, best efforts) |
| GET | `/api/stats/summary?period=week\|month\|year`, `/api/stats/records`, `/api/stats/trend` | Totals, records, trends |
| GET | `/api/load?days=` | Load, acute/chronic ratio, readiness |
| GET, POST, DELETE | `/api/sleep[/{id}]`, `/api/sleep/summary` | Sleep; manual entries |
| GET | `/api/metrics`, `/api/metrics/{metric}?start=&end=&aggregate=&fn=` | Metrics and series |
| GET | `/api/raw`, `/api/raw/{dataset}` | Raw Samsung Health datasets |
| GET, POST, PUT, DELETE | `/api/gym/templates[/{id}]` | Programs (writes blocked during a workout) |
| POST, GET, PUT, DELETE | `/api/gym/sessions[/{uuid}]`, `/api/gym/sessions/active` | Workouts; PUT saves the whole session (idempotent) |
| GET | `/api/gym/exercises?q=&muscle=`, `/api/gym/exercises/{id}[/image/{n}]` | Exercise library and personal history |
| GET | `/api/gym/progress` | Volume, muscles, records |
| GET, POST, DELETE | `/api/gym/measurements`, `/api/gym/media` | Body measurements, progress photos (token even to read) |
| POST | `/api/food/analyze`, `/api/food/transcribe` | AI meal analysis (NDJSON stream), audio transcription |
| GET, POST | `/api/meals`, `/api/meals/daily?days=` | Meals, daily totals |
| GET, PATCH, DELETE | `/api/meals/{id}`, `/api/meal-items/{id}` | Edit meals and items |
| GET, POST, DELETE | `/api/food/catalog`, `/api/food/saved` | Personal catalog, saved meals |
| GET, PUT | `/api/food/goals` | Nutrition goals and progress |
| GET | `/api/food/search?q=` | Catalog + food database search |
| POST | `/api/agent/chat`, `/api/agent/confirm` | Assistant chat and confirmations (NDJSON) |
| GET | `/api/coach/reports`, `/api/nutrition/reports` | Weekly reports (`POST …/reports/generate` to regenerate) |
| GET, POST | `/api/backups`, `/api/backups/{name}/restore` | Backups |
| GET, PUT | `/api/dashboard`, `/api/modules` | Dashboard layout, enabled modules |
| GET | `/api/config` | Server settings and download status |
| POST | `/mcp` | MCP server (`MCP_TOKEN`) |
