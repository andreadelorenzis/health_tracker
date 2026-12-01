# Development

```bash
python -m venv .venv && .venv/bin/pip install -r server/requirements-dev.txt
cd server && ../.venv/bin/python -m pytest -q
```

## Demo data
A dashboard full of realistic fake data (90 days of runs, gym workouts, sleep, metrics, measurements, meals and supplements), on a separate database:

```bash
cd server
DATA_DIR=/tmp/ht-demo INGEST_TOKEN=demo AUTO_DOWNLOAD=false ../.venv/bin/uvicorn app.main:app --port 8091 &
python ../scripts/seed_demo.py http://127.0.0.1:8091 demo
```

Use `127.0.0.1` rather than `localhost` on Windows, where `localhost` adds a delay to every request. `scripts/screenshots.py` regenerates the screenshots and the GIF in `docs/screenshots/` from such a server (Playwright + Chrome, ffmpeg for the GIF).

## Repository layout

| Path | Contents |
|---|---|
| `server/app/` | FastAPI backend, SQLite via SQLModel |
| `server/web/` | Dashboard: Preact + signals + htm, no build step |
| `server/tests/` | Server tests (pytest) |
| `android/app` | HealthSync phone app (Kotlin) |
| `android/wear` | Gym app for Wear OS (Kotlin, Compose) |
| `scripts/` | Demo data, screenshots, food database and exercise image packages |
| `data/` | Your database, backups, media (mounted in the container, never committed) |
