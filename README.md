# Health Tracker

A self-hosted dashboard for everything your Samsung Galaxy Watch records (runs, workouts, sleep, heart rate, steps, body measurements) plus a gym tracker, an AI meal logger and an AI assistant that can read and edit your data. One Docker container, one SQLite file, your data stays on your machine.

![Tour of the dashboard](docs/screenshots/tour.gif)

```
Galaxy Watch → Samsung Health (phone) → HealthSync app → server (Docker) → dashboard in the browser
```

> **Status:** beta, built for one person and used daily. The interface is in **Italian** for now; this README and the configuration are in English. It is a single-user app: one token protects writes, there are no accounts.

## Highlights

- **Activities and runs** — every workout from the watch, maps, heart-rate zones, splits, cadence, running dynamics, personal records, weekly and monthly trends.
- **Training load and readiness** — sRPE load, acute/chronic ratio and a readiness score from overnight HRV, sleeping heart rate and sleep duration.
- **Gym tracker** — block-based programs (straight sets, supersets, circuits, EMOM, AMRAP, intervals), live workouts from the phone browser or from a **Wear OS watch app**, rest timer, history, estimated 1RM, 876 exercises with images.
- **Sleep** — stages and hypnogram, 7/30-night averages, schedule regularity, overnight recovery.
- **Every other metric** Samsung Health exports (HRV, SpO₂, steps, floors, body composition, energy score…) with charts, plus the raw rows of the export.
- **Meals from text or voice** — "yesterday pizza, today oats and a banana for breakfast" becomes structured meals with macros, matched against a local database of **3.16 million foods** (Open Food Facts + USDA). Saved meals, a supplements catalog, goals, weekly trends and a diet-quality score.
- **AI assistant** on every page: asks the database with tools (or read-only SQL), and proposes edits that only happen after you press *Confirm*. Gemini, Claude or any OpenAI-compatible model, including local ones (Ollama, LM Studio).
- **Weekly reports** from an AI coach (training, recovery) and on nutrition.
- **Read-only MCP server**, so Claude Desktop, Claude Code or LM Studio can query your data.
- **Daily database backups** with one-click restore.

## Screenshots

| | | |
|---|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) **Dashboard** | ![Run detail](docs/screenshots/run-detail.png) **Run detail** | ![Training load](docs/screenshots/load.png) **Load and readiness** |
| ![Gym](docs/screenshots/gym.png) **Gym** | ![Workout](docs/screenshots/gym-session.png) **Workout history** | ![Exercise](docs/screenshots/gym-exercise.png) **Exercise progress** |
| ![Sleep](docs/screenshots/sleep.png) **Sleep** | ![Other data](docs/screenshots/data.png) **Other metrics** | ![Activities](docs/screenshots/activities.png) **Activities** |
| ![Meals](docs/screenshots/food.png) **Meals** | ![Nutrition analysis](docs/screenshots/food-stats.png) **Nutrition analysis** | ![Dark mode](docs/screenshots/dashboard-dark.png) **Dark mode** |

More in [`docs/screenshots/`](docs/screenshots/), including phone layouts. All screenshots use the demo data from `scripts/seed_demo.py`.

## How this project came to be

I wanted one place for my watch data, my gym sessions and what I eat, without sending everything to yet another cloud. Health Tracker is that place: it runs on a PC at home and I use it every day. It was written with heavy use of AI coding assistants (Claude Code), with me deciding what to build, reviewing and testing every change. Tests cover the server (`server/tests/`) and the watch app logic.

## What you need

| | Required? | Notes |
|---|---|---|
| Docker (Linux, or Docker Desktop on Windows/macOS) | yes | ~2.5 GB of disk with the food database |
| `INGEST_TOKEN` | yes | any long random string; protects every write |
| Samsung Galaxy Watch + Samsung Health | for automatic sync | other sources: see [Getting your data in](#getting-your-data-in) |
| `GEMINI_API_KEY` ([Google AI Studio](https://aistudio.google.com), free tier works) | for meal analysis, voice, reports and the default assistant | the rest of the dashboard works without it |
| `ANTHROPIC_API_KEY` | optional | Claude models for the assistant |
| A local model (Ollama, LM Studio…) | optional | assistant only, see [Local models](#local-models-and-other-providers) |

**What is tailored to one person:** single user and single token; Italian interface; sync from Samsung Health only (the Health Connect path is not used, see below); timezone defaults to `Europe/Rome` (`TZ_NAME`); the supplements catalog starts with five common supplements you can edit or delete.

## Quick start

```bash
git clone https://github.com/andreadelorenzis/health_tracker.git
cd health_tracker
cp .env.example .env        # set INGEST_TOKEN, and GEMINI_API_KEY if you have one
docker compose up -d --build
```

Open **http://localhost:8090** (or `http://<pc-ip>:8090` from the phone; change the port with `HOST_PORT`). To look around with fake data first, see [Demo data](#demo-data).

### Data downloaded on first start
The food database (`foods.db.gz`, 1.2 GB, 2 GB unpacked) and the exercise images (`exercise-images.zip`, 100 MB) are not in the repository or the Docker image. On first start the server downloads them in the background from `FOOD_DB_URL` and `EXERCISE_IMAGES_URL` in `.env`, which point to the [`data-2026.11.25` release](https://github.com/andreadelorenzis/health_tracker/releases/tag/data-2026.11.25). Progress is shown in **Impostazioni → Dati scaricati** (Settings → Downloaded data).

- Each file is checked against its `.sha256` published next to it (or against `FOOD_DB_SHA256` / `EXERCISE_IMAGES_SHA256` if you pin them).
- The download stays a `.part` file until the checksum matches. The database is unpacked to `foods.db.tmp` and renamed to `foods.db` only after it opens and looks valid; images are extracted to `data/exercises.tmp/` and the `data/exercises/.complete` marker is written last. An interrupted download never leaves a half-written database: on the next start it resumes (HTTP `Range`) or starts over.
- A wrong checksum discards the file; the server retries on the next start. Free space is checked first (about 2.8× the database package).
- `AUTO_DOWNLOAD=false` disables downloads; files can be put in place by hand (`docker cp foods.db health-tracker:/food-db/`). Files already present are never downloaded again.
- Private GitHub releases work too: set `GITHUB_TOKEN` (fine-grained, read-only *Contents* on that repository). The server goes through the GitHub API and follows the redirect to the signed URL without sending the token there.

### Running on a home server
- The container has `restart: unless-stopped`. On Linux, `sudo systemctl enable docker` starts it at boot.
- With `ufw`: `sudo ufw allow from 192.168.0.0/16 to any port 8090 proto tcp`.
- Give the server a fixed IP (DHCP reservation in the router) so the phone app keeps working.
- When the server is off, the phone app retries later; nothing is lost, the data stays in Samsung Health.
- **Do not expose it to the Internet as is.** It is plain HTTP with a single token, and the data is health data. Use a VPN such as Tailscale or WireGuard to reach it from outside.

## Getting your data in

### Samsung Health export (history)
1. On the phone: Samsung Health → ⋮ → Settings → **Download personal data**. You get a ZIP or a `samsunghealth_...` folder.
2. Copy it into `data/` and import it:

```bash
docker compose exec server python -m app.importers.samsung_export /data/samsunghealth_xxx.zip --dry-run   # preview
docker compose exec server python -m app.importers.samsung_export /data/samsunghealth_xxx.zip
```

or upload it over HTTP: `curl -H "Authorization: Bearer $INGEST_TOKEN" -F file=@export.zip http://localhost:8090/api/import/samsung-export`.

The import takes every workout (runs, automatic walks, other workouts) and **everything else in the export**: sleep with stages, heart rate, HRV, breathing, steps, floors, calories, weight, energy score and every other dataset, plus the raw rows. It can be repeated without duplicates; about 25 seconds for 80 days of data. An activity that arrives both from the export and from the app is merged when start and end match within ±60 s.

### HealthSync, the Android app (ongoing sync)
The app reads directly from Samsung Health with the **Samsung Health Data SDK**. Health Connect is not used: on non-Samsung phones Samsung Health often passes it no data at all.

1. Download the SDK from [developer.samsung.com](https://developer.samsung.com/health/data/overview.html) (Samsung account needed) and copy `samsung-health-data-api-1.1.0.aar` into `android/app/libs/`. It is not in this repository because of its license; for another version, update the file name in `android/app/build.gradle.kts`.
2. Enable **developer mode** in Samsung Health: Settings → About Samsung Health → Developer mode (Samsung Health Data SDK) → allow data read. Without it Samsung Health refuses access to apps it has not approved.
3. Open `android/` in Android Studio, build and install on the phone (Run ▶ with USB debugging, or *Build → Build APK(s)*).
4. In the app:
   - **Grant permissions**: workouts and their routes (for maps), then sleep, heart rate, steps, weight, oxygen, skin temperature, floors and energy score. Anything you do not grant is skipped.
   - **Server**: `http://<pc-ip>:8090` and your `INGEST_TOKEN`, then *Test connection*.
   - **Sync now** for the first sync (last 30 days). After that it syncs by itself when the phone joins a Wi-Fi network and every 30 minutes while on Wi-Fi. On Xiaomi/MIUI allow **Autostart** and set battery saver to **No restrictions**, or the system kills it in the background.

Running dynamics, VO₂max, sweat loss and thresholds come **only from the export** (the SDK does not expose them); per-sample cadence and the other metrics also come through the app.

Other watches (Garmin, Amazfit, files from Strava, GPX/FIT) are not supported yet; the ingest API (`POST /api/ingest/runs`, `/api/ingest/sleep`, `/api/ingest/metrics`) is the place to plug them in.

## Features in detail

### Dashboard and modules
The home page is a grid of cards: this week's kilometres and training, last night, today's calories and macros, metrics of your choice, coach report, weekly volume, records, a quick question to the assistant and more. **Modifica** (Edit) adds cards from a catalog, removes, reorders (drag or arrows), renames and resizes them. The layout is stored on the server, so phone and PC see the same dashboard.

Activities, Runs, Gym, Sleep and Meals are **modules** you can switch off in Settings → Modules (or with `MODULES` in `.env`, or `PUT /api/modules`). A disabled module disappears from menus and dashboard, and its tools are no longer given to the assistant, coach and MCP. Data, import and API keep working.

### Training load and readiness (`#/load`)
- **Load**: minutes × intensity of each workout (sRPE). Intensity comes from the session RPE in the gym tracker, else from average heart rate relative to `HR_MAX`, else from a typical value for the activity type.
- **Acute/chronic ratio**: last 7 days over the weekly average of the last 4 weeks. 0.8–1.3 is in line with previous weeks; above 1.5 the risk of overload grows.
- **Readiness** (0–100): last night's HRV and sleeping heart rate against your 30-day average, plus sleep duration against 7.5 h.

Simple estimates, not medical advice. The assistant reads them with the `training_load` tool.

### Activities and runs
All workouts with a chart by day, week or month, filters by type and a calendar. Runs have their own page and are the only activities that count for personal records. Sessions shorter than `MIN_ACTIVITY_S` (default 60 s) stay in the database but are hidden.

**Run detail**: map, heart rate with zone bands, pace, per-sample cadence, altitude, splits, best efforts in the run (with 🏆/🥈/🥉 badges when they are among your all-time best), running dynamics (stiffness, ground contact, flight time, vertical oscillation, asymmetry) and more.

### Gym
- **Programs** made of blocks: straight sets, supersets, circuits, EMOM, AMRAP, intervals. Each set has a type (warm-up, normal, drop, to failure, AMRAP), reps or a range (8–12), weight and duration. Drag ⠿ to reorder.
- **Live workout** (`#/gym/session`) from the phone browser: one row per set, ✓ to complete, rest timer that stays visible while scrolling, exercise swap, free workouts, exercises created on the fly. Every change is sent to the server immediately and kept on the phone if the server is unreachable.
- **Exercise library**: 876 exercises from [free-exercise-db](https://github.com/yuhonas/free-exercise-db) (public domain), two images each, English instructions; about 270 have an Italian name and search works in both languages. Custom exercises with your own notes and video links.
- **History and progress**: sets with target, done and rest; weekly volume, sets per muscle group, personal records (Epley estimated 1RM), per-exercise charts.
- **Activities**: a finished workout becomes a "Palestra" activity. When the watch also recorded a workout overlapping it by at least 80%, the two are linked and the sets get heart rate from the watch.
- **Measurements and photos**: weight, body fat and circumferences with trends; progress photos and videos with side-by-side comparison. Photos and videos are private: they live in `data/media/progress/`, need the token even to view, and are never given to the assistant or MCP.

#### Wear OS watch app (`android/wear`)
The workout on the wrist: start a program sent from the phone, see the current set and target, ✓ / ↶ / next exercise, wheels to change sets, reps and weight, a live data page (duration without pauses, heart rate coloured by zone, calories), pause and resume. Heart rate and calories come from Health Services. Programs are edited only on the dashboard; the watch sends back the recorded workout.

The watch app has the same applicationId as HealthSync (`io.github.andreadelorenzis.healthsync`) and talks to it over the Wearable Data Layer; HealthSync forwards everything to the server (`PUT /api/gym/sessions/{uuid}`, idempotent) and retries when the network is back. The workout survives the watch being away from the phone and the app being killed. Build both apps on the same machine (same debug key) or they will not talk: `./gradlew :app:assembleDebug :wear:assembleDebug`, then install the watch APK with `adb` over Wi-Fi debugging.

### Sleep and other metrics
**Sleep** (`#/sleep`): last night with score, stages and hypnogram, stages for the last 14/30/90 nights, 7- and 30-night averages, schedule regularity, overnight heart rate and HRV, every sleep including naps. A night belongs to the day you wake up. Nights without the watch can be added by hand.

**Other data** (`#/data`): every other Samsung Health metric grouped by category (heart, activity, body, sleep and recovery), each with its chart and table, plus the **raw rows** of every dataset in the export, nothing dropped except preferences, badges and social data.

### Meals
Type or dictate what you ate. One meal ("80 g pasta with tomato sauce, an apple and 6 g of creatine") or several ("last night pizza, this morning coffee and rusks, lunch at 13:30 rice and chicken"). There are no date, time or meal-type pickers: the AI infers them from the text.

1. A first Gemini call splits the text into meals with type, day ("yesterday", "Monday") and optional time.
2. For each meal Gemini (`FOOD_LLM_MODEL`) splits the foods and looks each one up, first in your **personal catalog**, then in the **food database**. Missing fibre values (common on EU labels) are estimated separately.
3. The steps appear live under the input box. The analysis runs on the server: reloading the page or switching device picks it up where it is.
4. You review a preview per meal (type, day, time, quantities), then **Save**. Values are recomputed by the server from the per-100 g data. Pieces stay pieces with estimated grams ("1 pc (≈118 g)").

Also: **food groups** for every item (used by the score), **goals** (healthy diet, cut, maintain, bulk, with defaults from EU reference intakes), editing of past meals and of per-100 g values, **voice input** (browser dictation, or recording transcribed by Gemini), **saved meals** and a **supplements catalog** logged with one tap, an **analysis** tab (7/30-day averages against goals, weekly trends, calories by meal type, most frequent foods, supplement adherence) and a weekly **diet score** (half diet quality, inspired by HEI-2020, AHEI-2010 and DQI-I; half goal adherence; formulas in `server/app/food/score.py`).

Meal texts and audio are sent to Google (Gemini). With the free Gemini tier, several meals at once can hit the rate limit: the client retries, the analysis is just slower. Gemini's free tier is also sometimes overloaded; then the analysis fails and can be retried.

#### Food database
`foods.db` is a separate SQLite file opened read-only, in the Docker volume `food-db` (`/food-db/foods.db`), not in `data/`: on Docker Desktop a folder mounted from Windows or macOS makes searches up to ten times slower, while a volume is as fast as on Linux. It is not personal data, so it is not backed up; delete the volume and it is downloaded again.

It contains [Open Food Facts](https://world.openfoodfacts.org) products (**ODbL**: © Open Food Facts contributors; the derived database is under ODbL) and generic foods from [USDA FoodData Central](https://fdc.nal.usda.gov) (public domain). Search is vector + full text: a multilingual embedding model (`paraphrase-multilingual-MiniLM-L12-v2` via fastembed, shipped in the image) over binary vectors kept in memory (~150 MB), re-ranked by cosine similarity, plus FTS5 on names and brands (exact names first). A search takes 0.2–0.4 s.

To build it yourself from the sources (Open Food Facts `food.parquet` from [Hugging Face](https://huggingface.co/datasets/openfoodfacts/product-database), FoodData Central *Foundation Foods* and *SR Legacy* JSON):

```bash
python -m venv .venv-fooddb && .venv-fooddb/bin/pip install -r scripts/food_db/requirements.txt
.venv-fooddb/bin/python scripts/food_db/build_food_db.py --off food.parquet \
    --fdc-foundation FDC_foundation_foods.json --fdc-sr FDC_SR_legacy.json --out-dir release/ [--gpu]
```

About 10 minutes with an NVIDIA GPU (`--gpu`, see the requirements file), a few hours on CPU. It also writes `foods.db.gz` and its `.sha256`, ready to publish. IDs are the source ones (barcode, fdcId), so saved meals stay linked across rebuilds. A [TiDB Cloud](https://tidbcloud.com) backend is still available with `FOOD_DB=tidb` and `TIDB_*`.

### AI assistant
The **Assistente** button at the bottom right of every page opens a chat with your data. It keeps the conversation while you move between pages.

- **Questions** are answered with tools: activities, run summaries, records, sleep, metrics, meals, daily totals, gym progress, food search, and `query_sql` for anything else. Each answer shows the steps taken and the tokens used.
- **Edits** (meals, catalog, activities, gym programs and workouts, measurements, goals, modules) appear as a card with a preview: **nothing happens until you press Confirm**, and every confirmed edit can be undone.
- **Safety**: `query_sql` runs on a read-only SQLite connection, one SELECT at a time, no `ATTACH`/`PRAGMA`/extensions, 3 s timeout, 200 rows max. Write tools touch one record per call, at most 5 per message, validated with the same limits as the API. On confirm the server runs the arguments it stored (the ones shown in the card), not anything sent by the browser. Every edit is logged in `agentaction` with the previous state.
- **Privacy**: questions and the data read by tools go to the model provider.

#### Models
Out of the box: Gemini (`GEMINI_API_KEY`, model `AGENT_MODEL`), **Claude Opus 5.5** and **Claude Sonnet 5.5** (`ANTHROPIC_API_KEY`). Models without a key show as unavailable. To choose others, create `data/agent_models.json`:

```json
[
  {"id": "gemini", "label": "Gemini Flash Lite", "provider": "gemini", "model": "gemini-3.1-flash-lite",
   "api_key_env": "GEMINI_API_KEY"},
  {"id": "claude", "label": "Claude Sonnet 5.5", "provider": "anthropic", "model": "claude-sonnet-5-5",
   "api_key_env": "ANTHROPIC_API_KEY", "options": {"max_tokens": 8000}}
]
```

- `api_key_env`: the **name** of the `.env` variable holding the key; keys never go in the JSON.
- `allow_write: false`: the model gets no write tools. `tool_set: "simple"`: no SQL, only specific tools (for small models).
- `options`: provider parameters (`temperature`, `max_tokens`, `thinking`, `timeout`). The Anthropic provider uses prompt caching.

#### Local models and other providers
The `openai_compat` provider talks to any OpenAI-compatible server: Ollama, LM Studio, llama.cpp, vLLM, DeepSeek, OpenAI, OpenRouter.

```json
{"id": "qwen", "label": "Qwen3 (Ollama)", "provider": "openai_compat", "model": "qwen3:1.7b",
 "base_url": "http://host.docker.internal:11434/v1", "allow_write": false, "tool_set": "simple",
 "options": {"timeout": 300}}
```

From the container the host is `host.docker.internal`; on Linux, Ollama must listen on all interfaces (`OLLAMA_HOST=0.0.0.0`). Small models answer simple questions well but get SQL and edits wrong easily: give them `tool_set: "simple"` and `allow_write: false`. Meal analysis currently needs Gemini.

### Weekly reports
Every week the assistant writes a **coach report** (running, other training, recovery, three tips) and a **nutrition report** (score, calories and macros against goals, weakest and strongest components, supplements, three tips), using read-only tools. They appear on the dashboard and in Meals → Analysis. The server is not always on, so they are written at the first start after Monday 06:00, then checked hourly. `COACH_MODEL_ID` picks the model; `COACH_AUTO=false` and `NUTRITION_REPORT_AUTO=false` turn them off.

### Backups
Every day at midnight (or as soon as the server is back on) the database is copied to `data/backups/` with SQLite's backup API, so the copy is consistent while the server writes. Kept: one per day for 7 days, one per week for 4 weeks, and one "before restore". **Settings** has the list, **Backup adesso** (back up now) and **Ripristina** (restore, confirmed by typing `RIPRISTINA`; the current state is backed up first).

To keep backups on another disk (an external drive, a NAS mount), set `BACKUP_HOST_DIR` in `.env` and create a `HEALTH_BACKUPS` file in that folder once. The server checks for it, so if the disk is not mounted the backups fall back to `data/backups/` instead of silently filling the main disk.

### MCP server
`http://<pc-ip>:8090/mcp` is a **read-only** [MCP](https://modelcontextprotocol.io) server with the assistant's read tools, for clients like Claude Code, Claude Desktop or LM Studio.

1. Set `MCP_TOKEN` in `.env` (different from `INGEST_TOKEN`) and restart. Without it the MCP server is off.
2. Register it: `claude mcp add --transport http health http://<pc-ip>:8090/mcp --header "Authorization: Bearer <MCP_TOKEN>"`, or in `mcp.json`: `{"mcpServers": {"health": {"url": "http://<pc-ip>:8090/mcp", "headers": {"Authorization": "Bearer <MCP_TOKEN>"}}}}` (for clients that only run local servers: `npx mcp-remote http://<pc-ip>:8090/mcp --header "Authorization: Bearer <MCP_TOKEN>"`).

With `MCP_PROPOSALS=true` the MCP also exposes write tools, but **calling them changes nothing**: they create pending proposals that you approve or reject in the dashboard (at most `MCP_PROPOSALS_MAX`). No MCP tool can approve.

## API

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

## Development

```bash
python -m venv .venv && .venv/bin/pip install -r server/requirements-dev.txt
cd server && ../.venv/bin/python -m pytest -q
```

### Demo data
A dashboard full of realistic fake data (90 days of runs, gym workouts, sleep, metrics, measurements, meals and supplements), on a separate database:

```bash
cd server
DATA_DIR=/tmp/ht-demo INGEST_TOKEN=demo AUTO_DOWNLOAD=false ../.venv/bin/uvicorn app.main:app --port 8091 &
python ../scripts/seed_demo.py http://127.0.0.1:8091 demo
```

Use `127.0.0.1` rather than `localhost` on Windows, where `localhost` adds a delay to every request. `scripts/screenshots.py` regenerates the screenshots and the GIF in `docs/screenshots/` from such a server (Playwright + Chrome, ffmpeg for the GIF).

### Repository layout

| Path | Contents |
|---|---|
| `server/app/` | FastAPI backend, SQLite via SQLModel |
| `server/web/` | Dashboard: Preact + signals + htm, no build step |
| `server/tests/` | Server tests (pytest) |
| `android/app` | HealthSync phone app (Kotlin) |
| `android/wear` | Gym app for Wear OS (Kotlin, Compose) |
| `scripts/` | Demo data, screenshots, food database and exercise image packages |
| `data/` | Your database, backups, media (mounted in the container, never committed) |

## License

Code: [GNU AGPL v3](LICENSE). Data: Open Food Facts under [ODbL](https://opendatacommons.org/licenses/odbl/1-0/) (© Open Food Facts contributors), USDA FoodData Central public domain, free-exercise-db [Unlicense](https://github.com/yuhonas/free-exercise-db/blob/main/LICENSE). Samsung Health Data SDK: not included, see Samsung's terms.
