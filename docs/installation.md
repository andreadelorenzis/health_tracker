# Installation

Quick start is in the [README](../README.md#quick-start). This page has the details.

## What you need

| | Required? | Notes |
|---|---|---|
| Docker (Linux, or Docker Desktop on Windows/macOS) | yes | ~2.5 GB of disk with the food database |
| `INGEST_TOKEN` | yes | any long random string; protects every write |
| Samsung Galaxy Watch + Samsung Health | for automatic sync | other sources: see [Getting your data in](data-sources.md) |
| `GEMINI_API_KEY` ([Google AI Studio](https://aistudio.google.com), free tier works) | for meal analysis, voice, reports and the default assistant | the rest of the dashboard works without it |
| `ANTHROPIC_API_KEY` | optional | Claude models for the assistant |
| A local model (Ollama, LM Studio…) | optional | assistant only, see [Local models](assistant.md#local-models-and-other-providers) |

**What is tailored to one person:** single user and single token; Italian interface; sync from Samsung Health only (the Health Connect path is not used, see [Getting your data in](data-sources.md)); timezone defaults to `Europe/Rome` (`TZ_NAME`); the supplements catalog starts with five common supplements you can edit or delete.

## Data downloaded on first start
The food database (`foods.db.gz`, 1.2 GB, 2 GB unpacked) and the exercise images (`exercise-images.zip`, 100 MB) are not in the repository or the Docker image. On first start the server downloads them in the background from `FOOD_DB_URL` and `EXERCISE_IMAGES_URL` in `.env`, which point to the [`data-2026.11.25` release](https://github.com/andreadelorenzis/health_tracker/releases/tag/data-2026.11.25). Progress is shown in **Impostazioni → Dati scaricati** (Settings → Downloaded data).

- Each file is checked against its `.sha256` published next to it (or against `FOOD_DB_SHA256` / `EXERCISE_IMAGES_SHA256` if you pin them).
- The download stays a `.part` file until the checksum matches. The database is unpacked to `foods.db.tmp` and renamed to `foods.db` only after it opens and looks valid; images are extracted to `data/exercises.tmp/` and the `data/exercises/.complete` marker is written last. An interrupted download never leaves a half-written database: on the next start it resumes (HTTP `Range`) or starts over.
- A wrong checksum discards the file; the server retries on the next start. Free space is checked first (about 2.8× the database package).
- `AUTO_DOWNLOAD=false` disables downloads; files can be put in place by hand (`docker cp foods.db health-tracker:/food-db/`). Files already present are never downloaded again.
- Private GitHub releases work too: set `GITHUB_TOKEN` (fine-grained, read-only *Contents* on that repository). The server goes through the GitHub API and follows the redirect to the signed URL without sending the token there.

## Running on a home server
- The container has `restart: unless-stopped`. On Linux, `sudo systemctl enable docker` starts it at boot.
- With `ufw`: `sudo ufw allow from 192.168.0.0/16 to any port 8090 proto tcp`.
- Give the server a fixed IP (DHCP reservation in the router) so the phone app keeps working.
- When the server is off, the phone app retries later; nothing is lost, the data stays in Samsung Health.
- **Do not expose it to the Internet as is.** It is plain HTTP with a single token, and the data is health data. Use a VPN such as Tailscale or WireGuard to reach it from outside.
