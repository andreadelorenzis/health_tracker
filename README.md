# Health Tracker

Dashboard personale per i dati del Samsung Galaxy Watch 7, in esecuzione sulla LAN di casa.

```
Watch → Samsung Health (telefono) → app HealthSync → server (Docker sul PC) → dashboard
```

L'app legge direttamente da Samsung Health con il Samsung Health Data SDK. Health Connect non si usa: su telefoni non Samsung, Samsung Health spesso non gli passa nessun dato. Lo storico completo si carica una volta con l'export ZIP di Samsung Health; l'app sincronizza poi gli ultimi giorni.

## Struttura

| Cartella | Contenuto |
|---|---|
| `server/` | Backend FastAPI + SQLite e dashboard web (`server/web/`) |
| `android/` | App HealthSync (Kotlin), da aprire con Android Studio |
| `data/` | Database SQLite (`health.db`), montato nel container |
| `scripts/seed_demo.py` | Genera corse finte per provare la dashboard |

## Avvio del server

```bash
cp .env.example .env    # poi imposta INGEST_TOKEN con un valore casuale
docker compose up -d --build
```

La dashboard è su **http://<ip-del-pc>:8090** (la porta si cambia con `HOST_PORT` nel file `.env`; la 8000 è già usata da Portainer).

### Avvio automatico e accesso dalla LAN
- Il container ha `restart: unless-stopped`, quindi riparte da solo quando parte Docker. Per far partire Docker all'avvio del PC: `sudo systemctl enable docker`.
- Se il firewall `ufw` è attivo: `sudo ufw allow from 192.168.0.0/16 to any port 8090 proto tcp`.
- Conviene assegnare al PC un **IP fisso** dal router (prenotazione DHCP), così l'URL nell'app non cambia.
- Il server risponde solo quando il PC è avviato su **Linux**. Se il PC è su Windows o spento, l'app riprova più tardi, e i dati non si perdono perché restano su Samsung Health.

## Import dello storico (export Samsung Health)

1. Sul telefono: Samsung Health → ⋮ → Impostazioni → **Scarica dati personali**. Si ottiene uno ZIP oppure una cartella `samsunghealth_...`.
2. Copia l'export in `data/` e lancia l'import:

```bash
# anteprima, senza scrivere nel DB
docker compose exec server python -m app.importers.samsung_export /data/samsunghealth_xxx.zip --dry-run
# import vero
docker compose exec server python -m app.importers.samsung_export /data/samsunghealth_xxx.zip
```

In alternativa puoi caricarlo via HTTP:

```bash
curl -H "Authorization: Bearer $INGEST_TOKEN" -F file=@export.zip http://localhost:8090/api/import/samsung-export
```

L'import prende tutti gli allenamenti (corse, camminate anche automatiche, altri allenamenti) e si può ripetere senza creare duplicati. Un'attività che arriva sia dall'export sia dall'app viene unita in una sola, se inizio e fine coincidono entro ±60 s.

## App Android (HealthSync)

1. **Samsung Health Data SDK**: scaricalo da [developer.samsung.com](https://developer.samsung.com/health/data/overview.html) (serve un account Samsung) e copia `samsung-health-data-api-1.1.0.aar` in `android/app/libs/`. Il file è escluso da git per la licenza Samsung. Con una versione diversa, aggiorna il nome in `android/app/build.gradle.kts`.
2. **Modalità sviluppatore di Samsung Health**: Samsung Health → Impostazioni → Informazioni su Samsung Health → Modalità sviluppatore (Samsung Health Data SDK) → attiva la lettura dati. Senza, Samsung Health rifiuta l'accesso: un'app personale non approvata da Samsung funziona solo così.
3. Apri la cartella `android/` con Android Studio. Se ti propone di aggiornare AGP o le dipendenze, accetta pure.
4. Compila e installa sul telefono: Run ▶ con il debug USB attivo, oppure *Build → Build APK(s)*.
5. Nell'app:
   - **Concedi permessi**: la schermata di Samsung Health. Abilita gli allenamenti e i relativi percorsi (per le mappe).
   - **Server**: URL `http://<ip-pc>:8090` e il token `INGEST_TOKEN` del file `.env`, poi *Prova connessione*.
   - **Sincronizza ora** per la prima sincronizzazione (ultimi 30 giorni). Dopo, la sincronizzazione parte da sola ogni ora quando il telefono è su Wi-Fi.

## Attività

La sezione **Attività** (`#/activities`) mostra tutti gli allenamenti: corse, camminate rilevate in automatico dall'orologio, allenamenti di forza, "altro allenamento" e così via. La pagina **Corse** continua a mostrare solo le corse, e solo le corse contano per i record personali.

- **Grafico**: il tempo di allenamento con i tab **Giorni** (14 giorni), **Settimane** (12) e **Mesi** (12), con le frecce per andare indietro nel tempo. La linea tratteggiata è la media, l'etichetta "max" è il periodo con più allenamento.
- **Metriche**: il tempo totale e, sotto, distanza, calorie, durata media di un allenamento e numero di sessioni.
- **Filtri**: toccando una barra si vedono solo le attività di quel giorno, settimana o mese. Il menu a tendina filtra per tipo e mostra solo i tipi presenti nei dati.
- **Calendario** (icona in alto a destra): un mese alla volta, con il colore più intenso nei giorni con più allenamento. Toccando un giorno se ne vedono le attività. Il pulsante **Oggi** torna al giorno corrente.

Lo storico arriva dall'import dell'export Samsung (vedi sopra), le attività nuove dall'app HealthSync.

## Pasti

La sezione **Pasti** della dashboard (`#/food`) registra quello che mangi a partire da una frase scritta o dettata, per esempio "80 g di pasta al pomodoro, una mela e 6 g di creatina".

1. Gemini (`FOOD_LLM_MODEL`) divide la frase nei singoli alimenti e li cerca, uno alla volta:
   - prima nel **catalogo personale**, che sta nel SQLite locale;
   - poi nel catalogo alimenti su **TiDB**: OpenFoodFacts + FDC, 5 shard, ricerca vettoriale (`all-MiniLM-L6-v2` via fastembed) e full-text.
2. Sotto la casella compaiono in tempo reale i passi del motore: ricerche, risultati, errori degli shard. Gli stessi passi finiscono anche nei log del container (`docker compose logs -f`).
3. Controlli l'anteprima (puoi correggere le quantità o togliere voci) e premi **Salva**. Il server ricalcola i valori dai dati per 100 g del DB.

Configurazione nel file `.env`: `GEMINI_API_KEY`, `TIDB_HOST`, `TIDB_USER`, `TIDB_PASSWORD`. Senza queste variabili la sezione mostra lo storico, ma non analizza nuovi pasti.

- **Token**: al primo inserimento la dashboard chiede `INGEST_TOKEN` e lo ricorda nel browser.
- **Voce**: su `localhost` usa la dettatura del browser. Dal telefono in HTTP apre il registratore e trascrive l'audio con Gemini, perché Chrome blocca il microfono sulle pagine non HTTPS.
- **Integratori**: si gestiscono nel **catalogo personale**, in fondo alla pagina, con unità (g, mg, capsule, UI), macro facoltative e note come "1 capsula ≈ 1 g". Vengono salvati come voci di tipo integratore e riassunti per giorno.
- **Privacy**: i testi e gli audio dei pasti vengono inviati a Google (Gemini). Lo storico resta nel database locale.

## API

| Metodo | Percorso | Note |
|---|---|---|
| POST | `/api/ingest/runs` | Batch di corse (token richiesto) |
| GET | `/api/ingest/last-sync` | Fine dell'ultima corsa ricevuta (token) |
| POST | `/api/import/samsung-export` | Upload dello ZIP (token) |
| GET | `/api/runs`, `/api/runs/{id}` | Lista corse (solo corsa e tapis roulant) e dettaglio di qualsiasi attività (FC, velocità, GPS, splits, best effort) |
| GET | `/api/activities?start=&end=&type=` | Tutte le attività, di ogni tipo |
| GET | `/api/activities/types` | Tipi di attività presenti nei dati, con il conteggio |
| GET | `/api/stats/summary?period=week\|month\|year` | Totali per periodo |
| GET | `/api/stats/records`, `/api/stats/trend` | Record personali e andamento |
| POST | `/api/food/analyze` | Analisi AI di un pasto, stream NDJSON di passi e risultato (token) |
| POST | `/api/food/transcribe` | Trascrizione di un audio (token) |
| GET/POST | `/api/meals` | Storico pasti / salvataggio di un pasto confermato (token per POST) |
| DELETE | `/api/meals/{id}` | Elimina un pasto (token) |
| GET | `/api/meals/daily?days=30` | Totali giornalieri e integratori |
| GET/POST/DELETE | `/api/food/catalog` | Catalogo personale (token per POST/DELETE) |
| POST | `/api/log_meal` | Compatibilità con la vecchia app di test di food_tracker: niente token e niente salvataggio |

La documentazione interattiva è su `http://<ip-pc>:8090/docs`.

## Sviluppo

```bash
python3 -m venv .venv && .venv/bin/pip install -r server/requirements-dev.txt
cd server && env -u PYTHONPATH ../.venv/bin/python -m pytest -q
# dashboard con dati finti su un DB separato:
env -u PYTHONPATH DATA_DIR=/tmp/ht-demo INGEST_TOKEN=demo ../.venv/bin/uvicorn app.main:app --port 8091 &
python3 ../scripts/seed_demo.py http://localhost:8091 demo
```

`env -u PYTHONPATH` serve perché il `PYTHONPATH` di ROS interferisce con il virtualenv.
