# Health Tracker

[![License: AGPL v3](https://img.shields.io/badge/license-AGPL%20v3-blue.svg)](LICENSE)
![Docker](https://img.shields.io/badge/runs%20on-Docker-2496ED?logo=docker&logoColor=white)
![Python](https://img.shields.io/badge/Python-FastAPI-3776AB?logo=python&logoColor=white)
![Status](https://img.shields.io/badge/status-beta-orange)

A self-hosted dashboard for your Samsung Galaxy Watch data (runs, workouts, sleep, heart rate, body measurements) with a gym tracker, an AI meal logger and an AI assistant that reads your data. One Docker container, one SQLite file, your data stays on your machine.

![Tour of the dashboard](docs/screenshots/tour.gif)

## Highlights

- **Runs and workouts** with maps, heart-rate zones, splits, records, training load and a daily readiness score.
- **Sleep** stages, averages and schedule regularity, plus every other metric Samsung Health exports.
- **Gym tracker** with programs, supersets and circuits, live workouts from the phone or a **Wear OS watch app**, 876 exercises.
- **Meals from text, voice or a photo**: "pizza last night, oats this morning" becomes meals with macros, matched against 3.16 million foods.
- **AI assistant** on every page: answers questions about your data and proposes edits you confirm. Gemini, Claude (API key or your Claude subscription) or local models (Ollama, LM Studio).
- **Weekly AI reports** on training and nutrition, a **read-only MCP server** for Claude Desktop and Claude Code, daily backups.

More in [Features](docs/features.md) and the [screenshots](docs/screenshots/).

## Requirements

> [!IMPORTANT]
> **Automatic sync works only with a Samsung Galaxy Watch** (through Samsung Health on an Android phone). Other watches (Garmin, Apple, Amazfit…) are not supported yet; the [ingest API](docs/api.md) is the place to plug them in.

- **Docker** (Linux, or Docker Desktop on Windows/macOS), about 2.5 GB of disk.
- **`GEMINI_API_KEY`** from [Google AI Studio](https://aistudio.google.com) (the free tier works) for meals, reports and the assistant. The rest works without it.
- The interface is in **Italian** for now. Single user: one token protects writes, there are no accounts.

## Quick start

```bash
git clone https://github.com/andreadelorenzis/health_tracker.git
cd health_tracker
cp .env.example .env        # set INGEST_TOKEN, and GEMINI_API_KEY if you have one
docker compose up -d --build
```

Open **http://localhost:8090**. On first start the food database and exercise images download in the background (about 1.3 GB). Then bring in your data with the [Samsung Health export or the HealthSync app](docs/data-sources.md).

Do not expose it to the Internet as is: use a VPN such as Tailscale. Details in [Installation](docs/installation.md).

## Documentation

| | |
|---|---|
| [Installation](docs/installation.md) | Requirements, first-start downloads, running on a home server |
| [Getting your data in](docs/data-sources.md) | Samsung Health export, HealthSync Android app |
| [Features](docs/features.md) | Dashboard, runs, load, gym and watch app, sleep, meals, food database, backups |
| [AI assistant](docs/assistant.md) | Models, local models, weekly reports, MCP server |
| [API](docs/api.md) | Endpoints |
| [Development](docs/development.md) | Tests, demo data, repository layout |

## How this project came to be

I wanted one place for my watch data, my gym sessions and what I eat, without sending everything to yet another cloud. It runs on a PC at home and I use it every day. It was built with heavy use of Claude Code, with me deciding what to build and reviewing and testing every change.

## License

Code: [GNU AGPL v3](LICENSE). Data: Open Food Facts under [ODbL](https://opendatacommons.org/licenses/odbl/1-0/) (© Open Food Facts contributors), USDA FoodData Central public domain, free-exercise-db [Unlicense](https://github.com/yuhonas/free-exercise-db/blob/main/LICENSE). Samsung Health Data SDK not included.

---

If you find it useful, a ⭐ helps others find it.
