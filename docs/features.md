# Features in detail

## Dashboard and modules
The home page is a grid of cards: this week's kilometres and training, last night, today's calories and macros, metrics of your choice, coach report, weekly volume, records, a quick question to the assistant and more. **Modifica** (Edit) adds cards from a catalog, removes, reorders (drag or arrows), renames and resizes them. The layout is stored on the server, so phone and PC see the same dashboard.

Activities, Runs, Gym, Sleep and Meals are **modules** you can switch off in Settings → Modules (or with `MODULES` in `.env`, or `PUT /api/modules`). A disabled module disappears from menus and dashboard, and its tools are no longer given to the assistant, coach and MCP. Data, import and API keep working.

## Training load and readiness (`#/load`)
- **Load**: minutes × intensity of each workout (sRPE). Intensity comes from the session RPE in the gym tracker, else from average heart rate relative to `HR_MAX`, else from a typical value for the activity type.
- **Acute/chronic ratio**: last 7 days over the weekly average of the last 4 weeks. 0.8–1.3 is in line with previous weeks; above 1.5 the risk of overload grows.
- **Readiness** (0–100): last night's HRV and sleeping heart rate against your 30-day average, plus sleep duration against 7.5 h.

Simple estimates, not medical advice. The assistant reads them with the `training_load` tool.

## Activities and runs
All workouts with a chart by day, week or month, filters by type and a calendar. Runs have their own page and are the only activities that count for personal records. Sessions shorter than `MIN_ACTIVITY_S` (default 60 s) stay in the database but are hidden.

**Run detail**: map, heart rate with zone bands, pace, per-sample cadence, altitude, splits, best efforts in the run (with 🏆/🥈/🥉 badges when they are among your all-time best), running dynamics (stiffness, ground contact, flight time, vertical oscillation, asymmetry) and more.

## Gym
- **Programs** made of blocks: straight sets, supersets, circuits, EMOM, AMRAP, intervals. Each set has a type (warm-up, normal, drop, to failure, AMRAP), reps or a range (8–12), weight and duration. Drag ⠿ to reorder.
- **Live workout** (`#/gym/session`) from the phone browser: one row per set, ✓ to complete, rest timer that stays visible while scrolling, exercise swap, free workouts, exercises created on the fly. Every change is sent to the server immediately and kept on the phone if the server is unreachable.
- **Exercise library**: 876 exercises from [free-exercise-db](https://github.com/yuhonas/free-exercise-db) (public domain), two images each, English instructions; about 270 have an Italian name and search works in both languages. Custom exercises with your own notes and video links.
- **History and progress**: sets with target, done and rest; weekly volume, sets per muscle group, personal records (Epley estimated 1RM), per-exercise charts.
- **Activities**: a finished workout becomes a "Palestra" activity. When the watch also recorded a workout overlapping it by at least 80%, the two are linked and the sets get heart rate from the watch.
- **Measurements and photos**: weight, body fat and circumferences with trends; progress photos and videos with side-by-side comparison. Photos and videos are private: they live in `data/media/progress/`, need the token even to view, and are never given to the assistant or MCP.

### Wear OS watch app (`android/wear`)
The workout on the wrist: start a program sent from the phone, see the current set and target, ✓ / ↶ / next exercise, wheels to change sets, reps and weight, a live data page (duration without pauses, heart rate coloured by zone, calories), pause and resume. Heart rate and calories come from Health Services. Programs are edited only on the dashboard; the watch sends back the recorded workout.

The watch app has the same applicationId as HealthSync (`io.github.andreadelorenzis.healthsync`) and talks to it over the Wearable Data Layer; HealthSync forwards everything to the server (`PUT /api/gym/sessions/{uuid}`, idempotent) and retries when the network is back. The workout survives the watch being away from the phone and the app being killed. Build both apps on the same machine (same debug key) or they will not talk: `./gradlew :app:assembleDebug :wear:assembleDebug`, then install the watch APK with `adb` over Wi-Fi debugging.

## Sleep and other metrics
**Sleep** (`#/sleep`): last night with score, stages and hypnogram, stages for the last 14/30/90 nights, 7- and 30-night averages, schedule regularity, overnight heart rate and HRV, every sleep including naps. A night belongs to the day you wake up. Nights without the watch can be added by hand.

**Other data** (`#/data`): every other Samsung Health metric grouped by category (heart, activity, body, sleep and recovery), each with its chart and table, plus the **raw rows** of every dataset in the export, nothing dropped except preferences, badges and social data.

**Resting heart rate**: Samsung Health does not export a daily resting heart rate, so the server computes one from the watch's minute-by-minute heart rate: the lowest 5-minute average while awake, away from sleep, workouts and gym sessions (`resting_hr`, days with at least 3 hours of such data). It also fills the average heart rate during sleep (`sleeping_hr`) on the days the export does not have it, which keeps readiness working with the automatic sync alone. Both are recomputed when new heart rate, sleep or workouts arrive. In Settings, heart rate zones can switch from % of max HR to **Karvonen** (% of heart rate reserve, with the median resting heart rate of the last 14 days).

## Meals
Type, dictate or photograph what you ate. One meal ("80 g pasta with tomato sauce, an apple and 6 g of creatine") or several ("last night pizza, this morning coffee and rusks, lunch at 13:30 rice and chicken"). There are no date, time or meal-type pickers: the AI infers them from the text.

1. A first model call splits the text into meals with type, day ("yesterday", "Monday") and optional time.
2. For each meal the model (Gemini `FOOD_LLM_MODEL`, or the one in `FOOD_MODEL_ID`: see [assistant.md](assistant.md#meals-with-another-model)) splits the foods and looks each one up, first in your **personal catalog**, then in the **food database**. Missing fibre values (common on EU labels) are estimated separately.
3. The steps appear live under the input box. The analysis runs on the server: reloading the page or switching device picks it up where it is.
4. You review a preview per meal (type, day, time, quantities), then **Save**. Values are recomputed by the server from the per-100 g data. Pieces stay pieces with estimated grams ("1 pc (≈118 g)").

Also: **food groups** for every item (used by the score), **goals** (healthy diet, cut, maintain, bulk, with defaults from EU reference intakes), editing of past meals and of per-100 g values, **voice input** (browser dictation, or recording transcribed by Gemini or a local faster-whisper server), **meal photos** (always Gemini: the photo becomes a text description with estimated grams, using what you already typed as a note, which you check before **Analyze**), **saved meals** and a **supplements catalog** logged with one tap, an **analysis** tab (7/30-day averages against goals, weekly trends, calories by meal type, most frequent foods, supplement adherence) and a weekly **diet score** (half diet quality, inspired by HEI-2020, AHEI-2010 and DQI-I; half goal adherence; formulas in `server/app/food/score.py`).

Meal texts and audio are sent to Google (Gemini), unless you use a local model and transcription server; photos always go to Gemini. With the free Gemini tier, several meals at once can hit the rate limit: the client retries, the analysis is just slower. Gemini's free tier is also sometimes overloaded; then the analysis fails and can be retried.

### Food database
`foods.db` is a separate SQLite file opened read-only, in the Docker volume `food-db` (`/food-db/foods.db`), not in `data/`: on Docker Desktop a folder mounted from Windows or macOS makes searches up to ten times slower, while a volume is as fast as on Linux. It is not personal data, so it is not backed up; delete the volume and it is downloaded again.

It contains [Open Food Facts](https://world.openfoodfacts.org) products (**ODbL**: © Open Food Facts contributors; the derived database is under ODbL) and generic foods from [USDA FoodData Central](https://fdc.nal.usda.gov) (public domain). Search is vector + full text: a multilingual embedding model (`paraphrase-multilingual-MiniLM-L12-v2` via fastembed, shipped in the image) over binary vectors kept in memory (~150 MB), re-ranked by cosine similarity, plus FTS5 on names and brands (exact names first). A search takes 0.2–0.4 s.

To build it yourself from the sources (Open Food Facts `food.parquet` from [Hugging Face](https://huggingface.co/datasets/openfoodfacts/product-database), FoodData Central *Foundation Foods* and *SR Legacy* JSON):

```bash
python -m venv .venv-fooddb && .venv-fooddb/bin/pip install -r scripts/food_db/requirements.txt
.venv-fooddb/bin/python scripts/food_db/build_food_db.py --off food.parquet \
    --fdc-foundation FDC_foundation_foods.json --fdc-sr FDC_SR_legacy.json --out-dir release/ [--gpu]
```

About 10 minutes with an NVIDIA GPU (`--gpu`, see the requirements file), a few hours on CPU. It also writes `foods.db.gz` and its `.sha256`, ready to publish. IDs are the source ones (barcode, fdcId), so saved meals stay linked across rebuilds.

## Backups
Every day at midnight (or as soon as the server is back on) the database is copied to `data/backups/` with SQLite's backup API, so the copy is consistent while the server writes. Kept: one per day for 7 days, one per week for 4 weeks, and one "before restore". **Settings** has the list, **Backup adesso** (back up now) and **Ripristina** (restore, confirmed by typing `RIPRISTINA`; the current state is backed up first).

To keep backups on another disk (an external drive, a NAS mount), set `BACKUP_HOST_DIR` in `.env` and create a `HEALTH_BACKUPS` file in that folder once. The server checks for it, so if the disk is not mounted the backups fall back to `data/backups/` instead of silently filling the main disk.
