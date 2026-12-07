# Changelog

Formato ispirato a [Keep a Changelog](https://keepachangelog.com/it/1.1.0/), versioni [SemVer](https://semver.org/lang/it/).
Le versioni dell'app hanno tag `vX.Y.Z`; i pacchetti di dati scaricati al primo avvio hanno tag separati `data-AAAA.MM.GG`.

## [Unreleased]

### Added
- **Meal photos**: the camera button on the Meals page sends the photo to Gemini, which describes the meal with estimated grams (using any text already typed as a note); you check the text and analyze it as usual.
- **AI models in Settings**: one model for everything (assistant, meal analysis, reports, food groups), saved on the server and shared with the assistant panel's picker, plus a separate model for meal photos (Gemini or Claude). They override `FOOD_MODEL_ID` and `COACH_MODEL_ID`.
- **Claude with your subscription**: "Claude Opus/Sonnet (abbonamento)" models run Claude Code in headless mode (`claude -p`) with a Claude Pro/Max token instead of an API key, for the assistant, the reports, the meals and the meal photos. Opt-in: `INSTALL_CLAUDE_CODE=true` and `CLAUDE_CODE_OAUTH_TOKEN` (see docs/assistant.md).

## [v0.9.0-beta.1] - 2026-12-05

First public release. The data packages are still those of [`data-2026.11.25`](https://github.com/andreadelorenzis/health_tracker/releases/tag/data-2026.11.25), downloaded on first start without any token.

### Added
- **Meals with any model**: meal analysis, the split into meals, food groups and fibre estimates go through the assistant's providers with structured output. `FOOD_MODEL_ID` picks an entry of `agent_models.json` (Claude, or a local model on Ollama, LM Studio...); empty keeps Gemini `FOOD_LLM_MODEL`. Voice notes can use an OpenAI-compatible transcription server such as faster-whisper (`TRANSCRIBE_BASE_URL`).
- **Daily resting heart rate** computed from the watch's minute-by-minute heart rate (lowest 5-minute average while awake, away from sleep and workouts), plus the average heart rate during sleep on the days the export lacks it. Both feed readiness, the assistant, the coach and the MCP server.
- **Karvonen heart rate zones** (% of heart rate reserve) as an option in Settings → Profile.
- **Workouts shared between web app and watch**: resume from the exact exercise, changes synced both ways during the workout, history of the last workouts on the watch, summaries with circuits grouped by round.
- **Circuits on the watch**: exercises alternate one set at a time, with the current round.
- **Interval workouts** with exact splits from the Samsung Health export.
- **AI personalities** for chat and weekly reports (motivator, critic, drill sergeant and more).
- Morning, afternoon and evening snacks instead of a single snack; demo data for every section (`scripts/seed_demo.py`).

### Changed
- English README, docs, `.env.example` and code comments; the dashboard is still in Italian.
- License: AGPL-3.0. Android packages renamed to `io.github.andreadelorenzis.*` (installed apps must be reinstalled and set up again).
- Backups in `data/backups` by default (`BACKUP_HOST_DIR` for another disk).
- Default Gemini model: `gemini-3.5-flash-lite`.

### Removed
- TiDB as a food database: only the local `foods.db`.
- `GITHUB_TOKEN` and downloads from private GitHub releases: the data packages are public.
- The legacy frontend.

### Fixed
- Changing an item's amount in the same unit rescales its grams.
- Meal analysis no longer stops when the console cannot print emoji.

## [v0.1.0-alpha.1] - 2026-11-25

Prima versione con un numero. Riassume quello che c'è dopo i primi 90 commit (dal 7/11/2026).

### Cosa c'è
- **Server** FastAPI + SQLite in Docker, con dashboard web: attività e corse, carico e recupero, palestra, sonno, altri dati di Samsung Health, pasti.
- **App Android** HealthSync (sincronizzazione da Samsung Health) e app Palestra per Galaxy Watch (Wear OS).
- **Pasti** da testo o voce con Gemini: più pasti insieme, catalogo personale, pasti salvati, obiettivi, analisi e punteggio dell'alimentazione.
- **Palestra**: programmi a blocchi, allenamento dal browser o dall'orologio, storico, record, misure e foto.
- **Assistente IA** con conferma delle modifiche, report settimanali di coach e alimentazione, server MCP.
- **Backup** automatici del database con ripristino dalla dashboard.

### Novità di questa versione
- **DB alimenti locale** (`foods.db`, 3,16 milioni di alimenti da Open Food Facts e USDA FoodData Central) al posto di TiDB, che resta selezionabile con `FOOD_DB=tidb`. Ricerca vettoriale multilingue con indice binario in memoria e full-text con FTS5: 0,2-0,4 s per ricerca. Si genera con `scripts/food_db/build_food_db.py`, che corregge il vecchio notebook di import (alimenti FDC Foundation da 95 a 321, recuperati i prodotti con le calorie solo in kJ).
- **Download al primo avvio** di DB alimenti e immagini degli esercizi (`FOOD_DB_URL`, `EXERCISE_IMAGES_URL`): checksum verificato, ripresa dei download interrotti, rename atomico (mai un file a metà), stato in Impostazioni → Dati scaricati. Supporta le release di repository GitHub privati con `GITHUB_TOKEN`.
- Il DB alimenti sta nel volume Docker `food-db`: su Docker Desktop la cartella `data/` montata rendeva le ricerche lente.
- Immagini degli esercizi fissate a un commit di free-exercise-db e scritte in modo atomico anche quando si scaricano al volo.
- `CONTAINER_NAME` nel `.env`, per far girare due installazioni sullo stesso computer.

### Correzioni
- `.gitignore`: la regola `data/` escludeva anche `server/app/gym/data/`, quindi i JSON della libreria esercizi non erano nel repository e un clone non partiva.

### Dati
- [`data-2026.11.25`](https://github.com/andreadelorenzis/health_tracker/releases/tag/data-2026.11.25): `foods.db.gz` (1,23 GB) ed `exercise-images.zip` (99 MB), con i checksum.

[v0.9.0-beta.1]: https://github.com/andreadelorenzis/health_tracker/releases/tag/v0.9.0-beta.1
[v0.1.0-alpha.1]: https://github.com/andreadelorenzis/health_tracker/releases/tag/v0.1.0-alpha.1
