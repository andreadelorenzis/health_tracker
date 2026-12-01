# Getting your data in

## Samsung Health export (history)
1. On the phone: Samsung Health → ⋮ → Settings → **Download personal data**. You get a ZIP or a `samsunghealth_...` folder.
2. Copy it into `data/` and import it:

```bash
docker compose exec server python -m app.importers.samsung_export /data/samsunghealth_xxx.zip --dry-run   # preview
docker compose exec server python -m app.importers.samsung_export /data/samsunghealth_xxx.zip
```

or upload it over HTTP: `curl -H "Authorization: Bearer $INGEST_TOKEN" -F file=@export.zip http://localhost:8090/api/import/samsung-export`.

The import takes every workout (runs, automatic walks, other workouts) and **everything else in the export**: sleep with stages, heart rate, HRV, breathing, steps, floors, calories, weight, energy score and every other dataset, plus the raw rows. It can be repeated without duplicates; about 25 seconds for 80 days of data. An activity that arrives both from the export and from the app is merged when start and end match within ±60 s.

## HealthSync, the Android app (ongoing sync)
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
