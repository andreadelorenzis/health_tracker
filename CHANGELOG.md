# Changelog

Formato ispirato a [Keep a Changelog](https://keepachangelog.com/it/1.1.0/), versioni [SemVer](https://semver.org/lang/it/).
Le versioni dell'app hanno tag `vX.Y.Z`; i pacchetti di dati scaricati al primo avvio hanno tag separati `data-AAAA.MM.GG`.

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

[v0.1.0-alpha.1]: https://github.com/andreadelorenzis/health_tracker/releases/tag/v0.1.0-alpha.1
