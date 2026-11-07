# Health Tracker

Dashboard personale per i dati del Samsung Galaxy Watch 7, in esecuzione sulla LAN di casa.

```
Watch → Samsung Health → Health Connect (telefono) → app HealthSync → server (Docker sul PC) → dashboard
```

Per lo storico completo si importa una volta l'export ZIP di Samsung Health, perché Health Connect di base legge solo gli ultimi 30 giorni.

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
- Il server risponde solo quando il PC è avviato su **Linux**. Se il PC è su Windows o spento, l'app riprova più tardi, e i dati non si perdono perché restano su Health Connect.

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

L'import si può ripetere senza creare duplicati. Una corsa che arriva sia dall'export sia da Health Connect viene unita in una sola, se l'orario di inizio coincide entro ±60 s.

## App Android (HealthSync)

1. Apri la cartella `android/` con Android Studio. Se ti propone di aggiornare AGP o le dipendenze, accetta pure.
2. Compila e installa sul telefono: Run ▶ con il debug USB attivo, oppure *Build → Build APK(s)*.
3. Nell'app:
   - **Concedi permessi**: il dialog di Health Connect. Abilita tutto, anche "percorsi", "in background" e "cronologia".
   - **Server**: URL `http://<ip-pc>:8090` e il token `INGEST_TOKEN` del file `.env`, poi *Prova connessione*.
   - **Sincronizza ora** per la prima sincronizzazione. Dopo, la sincronizzazione parte da sola ogni ora quando il telefono è su Wi-Fi.
4. In Samsung Health verifica che la condivisione con Health Connect sia attiva: Impostazioni → Health Connect.

## API

| Metodo | Percorso | Note |
|---|---|---|
| POST | `/api/ingest/runs` | Batch di corse (token richiesto) |
| GET | `/api/ingest/last-sync` | Fine dell'ultima corsa ricevuta (token) |
| POST | `/api/import/samsung-export` | Upload dello ZIP (token) |
| GET | `/api/runs`, `/api/runs/{id}` | Lista corse e dettaglio (FC, velocità, GPS, splits, best effort) |
| GET | `/api/stats/summary?period=week\|month\|year` | Totali per periodo |
| GET | `/api/stats/records`, `/api/stats/trend` | Record personali e andamento |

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
