# Report della notte del 13/11/2026

Branch: `night/2026-11-13` (nessun push). Il DB reale e il container non sono stati toccati: le prove girano su una copia del DB.

**In breve**: tutti e 10 i punti sono fatti e committati. Server: 94 test verdi (erano 51). App Android: HealthSync, app Palestra e app per l'orologio compilano; 10 unit test verdi. Tutte le pagine della dashboard sono state caricate con i dati reali in un browser simulato, senza errori. Quello che resta da verificare a mano è soprattutto su telefono e orologio (sezione "Da fare al mattino").

## Da fare al mattino
1. **Rivedi e unisci il branch**: `git log main..night/2026-11-13` (19 commit), poi `git checkout main && git merge night/2026-11-13`.
2. **`.env`**: aggiungi almeno `MCP_TOKEN` se vuoi l'MCP; le altre variabili sono facoltative (tabella sotto).
3. **Deploy**: `docker compose up -d --build`. Applica anche `extra_hosts` per Ollama. Entro un minuto il server scrive il report del coach della settimana scorsa (una chiamata a Gemini).
4. **Reimporta l'export** per avere sonno e metriche: `docker compose exec server python -m app.importers.samsung_export /data/samsunghealth_andredelo99_20261107025693` (circa 25 s).
5. **Telefono**: reinstalla HealthSync (`android/`), concedi i permessi nuovi, "Sincronizza ora". Installa l'app Palestra (`android-gym/app`) e fai una prima sincronizzazione a casa.
6. **Orologio**: installa `android-gym/wear` via ADB (istruzioni nel README, sezione Palestra).

## Stato

| # | Punto | Stato |
|---|---|---|
| 1 | Fix piccoli e modifica dei pasti nella UI | fatto |
| 2 | Adapter OpenAI-compatibile + Ollama | fatto |
| 3 | Server MCP in sola lettura | fatto |
| 4 | Report settimanale del coach | fatto |
| 5 | Import completo, Sonno, Altri dati | fatto |
| 6 | Dashboard personalizzabile | fatto |
| 7 | Workout tracker | fatto |
| 8 | HealthSync: sonno e altri dati | fatto |
| 9 | App Android Palestra | fatto |
| 10 | App Wear OS | fatto |

## Variabili nuove per il `.env`
Tutte facoltative; sono descritte in `.env.example`.

| Variabile | Default | A cosa serve |
|---|---|---|
| `MIN_ACTIVITY_S` | `60` | Le attività più corte restano nel DB ma non compaiono in liste e statistiche |
| `DASHBOARD_NO_TOKEN` | `false` | `true`: dalla rete di casa la dashboard non chiede il token |
| `MCP_TOKEN` | vuoto | Token del server MCP; vuoto = MCP spento |
| `COACH_MODEL_ID` | vuoto | Modello del report del coach (vuoto = il primo disponibile) |
| `COACH_AUTO` | `true` | `false`: niente report automatico il lunedì |
| `BACKUP_AUTO` | `true` | `false`: niente backup notturno del database |
| `BACKUP_HOST_DIR` | `/mnt/backup_hdd/health-tracker` | Cartella dei backup sull'host (HDD esterno) |

## 1. Fix piccoli e modifica dei pasti
- **Tab**: ordine Attività · Corse · Pasti · Assistente. La pagina Corse è su `#/runs`; `#/` apre Attività (diventerà la Dashboard al punto 6). Sul telefono il menu scorre in orizzontale.
- **Sessioni brevi**: nascoste sotto i 60 s in liste, statistiche, record, calendario e tool dell'assistente. Nella pagina Attività c'è la casella "brevi" per rivederle. Le API di lista accettano `include_short=true`.
- **`DASHBOARD_NO_TOKEN`**: vale solo per richieste da loopback o da reti private. Sincronizzazione (`/api/ingest/*`) e import chiedono sempre il token.
  - Limite: dietro Docker Desktop tutte le richieste possono arrivare con l'IP interno di Docker, quindi sembrano "di casa". Va bene sulla LAN; non è una protezione verso Internet.
- **Modifica dei pasti**: nello storico della pagina Pasti ogni pasto ha la matita ✏️. Si cambiano data, ora e tipo, le quantità, si tolgono voci e se ne aggiungono con una frase ("30 g di parmigiano"). Niente viene salvato finché non premi Salva.
- **Frontend**: il router ora è una tabella di sezioni (`registerView`) e l'avvio è in `server/web/main.js`; le sezioni nuove avranno un file ciascuna.
- Come provarlo: pagina Attività (casella "brevi"), pagina Pasti (matita su un pasto).
- **Da verificare a mano**: l'editor dei pasti (la pagina si carica, ma il salvataggio delle modifiche non l'ho cliccato) e il menu su un telefono vero.

## 2. Adapter OpenAI-compatibile + Ollama
- Nuovo provider `openai_compat` (`server/app/agent/providers/openai_compat.py`): un solo adattatore per Ollama, LM Studio, llama.cpp, vLLM, DeepSeek, OpenAI, OpenRouter. La chiave è facoltativa.
- Scaricato `qwen3:1.7b` (1,4 GB). Nessun altro modello.
- **Prova reale** su copia del DB, con `tool_set: "simple"` e sola lettura: alla domanda "Quante corse ho fatto questa settimana e quanti km in totale?" ha chiamato `running_summary` e ha risposto 0 corse e 0 km, che è il dato giusto. Tempo: 72 secondi sulla CPU di questo PC, quasi tutto per la prima risposta (caricamento del modello).
- Per usarlo crea `data/agent_models.json` (esempio completo nel README, sezione Assistente → Modelli locali). Dal container Ollama si raggiunge su `http://host.docker.internal:11434/v1`: ho aggiunto `extra_hosts` a `docker-compose.yml`, quindi serve `docker compose up -d` per applicarlo.
- Su Linux Ollama deve ascoltare su tutte le interfacce (`OLLAMA_HOST=0.0.0.0`), altrimenti il container non lo raggiunge.
- **Da sapere**: un modello così piccolo va bene per domande semplici con i tool specifici. Non gli ho dato né l'SQL né le scritture.

## 3. Server MCP in sola lettura
- `http://<ip-pc>:8090/mcp`, trasporto Streamable HTTP. Espone gli 11 tool di lettura dell'assistente con gli stessi schemi; i tool di scrittura non esistono per l'MCP (c'è un test).
- Token dedicato `MCP_TOKEN`. Finché non lo imposti nel `.env`, `/mcp` risponde 503. `DASHBOARD_NO_TOKEN` qui non vale.
- **Prove su copia del DB**: `initialize`, `tools/list` e `tools/call` con curl; elenco dei tool letto anche con **MCP Inspector** (`npx`, senza installazioni globali). 401 senza token.
- Come registrarlo in Claude Code, Claude Desktop e LM Studio: README, sezione "Server MCP". Non l'ho registrato io nei tuoi client.
- Nuova dipendenza: `mcp==2.3.0`.

## 4. Report settimanale del coach
- Card "Report del coach" in cima alla pagina Assistente: report della settimana conclusa, elenco di quelli passati, pulsante Rigenera.
- Generazione automatica al primo avvio utile dopo lunedì alle 06:00 (il server ricontrolla ogni ora). Usa solo i tool di lettura e non salva conversazioni.
- **Prova reale** con Gemini su copia del DB: report della settimana 2–8 novembre generato in 4 secondi, circa 6.500 token. Ha notato da solo che non ci sono corse nella settimana, 8 camminate per 21,6 km e pasti registrati solo in due giorni.
- Variabili: `COACH_MODEL_ID` (quale modello), `COACH_AUTO=false` per spegnere l'automatismo.
- **Da sapere**: appena fai il deploy, entro un minuto dall'avvio il server scriverà il report della settimana scorsa (una chiamata a Gemini).

## 5. Import completo, Sonno, Altri dati
- **Import**: l'import dell'export ora prende anche sonno, metriche e righe grezze (`server/app/importers/samsung_data.py`). Stesso comando di prima; si può ripetere senza doppioni.
- **Prova sull'export reale** (copia del DB): 24 secondi; DB da 16 a 55 MB.
  - Sonno: 113 sonni, 5.224 fasi.
  - Metriche: circa 212.000 valori in 24 metriche. Le più grandi: movimento 59.250, frequenza cardiaca 57.803, HRV 38.600 + 38.550, respirazione 14.586, passi ogni 10 minuti 1.501. Le giornaliere (passi, distanza, piani, calorie, tempo attivo) hanno 107 giorni.
  - Dati grezzi: 37 dataset, circa 16.000 righe (tutti i CSV tranne preferenze, badge, social e gli allenamenti già importati).
  - File JSON collegati: censiti per dataset nel risultato dell'import; quelli con serie utili (FC, HRV, respirazione, movimento, passi, recupero FC) sono importati come metriche. `sleep_raw_data` (dati grezzi dei sensori, 1 MB) e i dettagli degli allenamenti non sono importati come metriche.
- **Sezione Sonno** (`#/sleep`): ultima notte, ipnogramma, 30 notti per fase, medie a 7 e 30 notti, regolarità degli orari, elenco con i pisolini.
- **Sezione Altri dati** (`#/data`): metriche per categoria con grafico e tabella, e i dataset grezzi sfogliabili.
- **Assistente**: 5 tool nuovi di lettura (`sleep_summary`, `list_sleep`, `list_metrics`, `metric_series`, `list_raw_datasets`), disponibili anche via MCP.
- **Per vederli in produzione**, dopo il deploy rilancia l'import: `docker compose exec server python -m app.importers.samsung_export /data/samsunghealth_andredelo99_20261107025693`.
- **Da sapere**:
  - L'export finisce il 5 novembre: finché HealthSync non sincronizza il sonno (punto 8), le ultime notti mancano e "Media 7 notti" resta vuota.
  - Un sonno sotto le 3 ore iniziato tra le 9 e le 20 è considerato un pisolino.
  - Peso: nell'export c'è un solo valore (74 kg, 1 ottobre).
- **Da verificare a mano**: l'aspetto grafico (ipnogramma, grafici). Le pagine si caricano senza errori con i dati reali (vedi Prove end-to-end).

## 6. Dashboard personalizzabile
- Nuova home `#/` con il menu: Dashboard · Attività · Corse · Sonno · Altri dati · Pasti · Assistente.
- 16 tipi di card: km settimana e mese, ultima corsa, volume settimanale, record, ultima attività, allenamento della settimana, ultima notte, media sonno, calorie di oggi, proteine medie, integratori, metrica a scelta (con mini grafico), report del coach, domanda all'assistente.
- **Modifica**: aggiungi dal catalogo, togli, riordina (drag su desktop, frecce su touch), rinomina, larghezza (stretta/media/larga), impostazioni della metrica, ripristino del predefinito.
- Layout salvato sul server (`GET/PUT/DELETE /api/dashboard`, tabella `setting`); ogni card carica i suoi dati da sola e mostra il proprio errore.
- **Da verificare a mano**: aspetto e trascinamento delle card. Caricamento e modalità Modifica provati nel browser simulato.

## 7. Workout tracker
- **Server** (`server/app/gym/`): libreria esercizi, workout (blueprint) a blocchi, sessioni con UUID e `PUT` idempotente, collegamento alle attività con FC per serie, progressi e record, misure, foto e video privati. 8 test, più 2 sui tool dell'assistente.
- **Regole verificate dai test**: la sessione è una copia del workout; finché un allenamento è in corso le modifiche ai workout danno 409 (anche dall'assistente); una sola sessione in corso; le foto non si vedono senza token.
- **Esercizi**: free-exercise-db, licenza Unlicense verificata. Il JSON (876 esercizi, 870 KB) è nel repository, quindi la libreria si popola da sola al primo avvio. Le immagini si scaricano alla prima apertura (una immagine circa 70 KB) e restano in `data/exercises/`.
  - Nomi italiani: **270** esercizi tradotti (i più comuni: bilanciere, manubri, cavi, macchine, corpo libero, kettlebell). Gli altri restano in inglese; la ricerca trova entrambi. Al riavvio i nomi nuovi arrivano anche in un DB già popolato, senza toccare quelli modificati a mano.
- **Web** (`#/gym`): riepilogo, editor dei workout, libreria con dettaglio e progressi, storico, misure e foto con confronto. Modalità workout (`#/gym/session`) con focus sulla serie, recupero, menu di modifica e visuale completa. Il dettaglio di un'attività di palestra mostra la sessione.
- **Assistente**: 15 tool (8 di lettura, 7 di scrittura). Con un allenamento in corso il system prompt contiene la sessione e la serie corrente.
- **Prova reale con Gemini**: "Creami un workout Petto e tricipiti: panca piana con bilanciere 4x8, croci con manubri 3x12, push down con corda 3x12" → ha cercato i tre esercizi in italiano, proposto il workout giusto e dopo la conferma l'ha creato.
- **Sistemati a fine notte**:
  - il timer dei blocchi EMOM/AMRAP/intervalli legge la durata dal workout (senza time cap: EMOM = un minuto per giro);
  - un allenamento dell'orologio che arriva dopo la fine della sessione prende il collegamento: la sessione passa a quell'attività (che ha la FC), con FC per serie, e l'attività creata dalla palestra viene eliminata. Con test.
- **Limite**: la modalità web funziona solo online, come previsto (l'offline è dell'app Android).
- **Da verificare a mano**: aspetto della modalità workout su telefono, timer di recupero e vibrazione. Avvio di un allenamento e "Completa" provati nel browser simulato: la serie risulta fatta sul server.

## 8. HealthSync: sonno e altri dati
- **Server**: `POST /api/ingest/sleep`, `POST /api/ingest/metrics` e `GET /api/ingest/last-sync-data` (fatti al punto 5, con i test). Il sonno dell'app si unisce a quello dell'export se inizio e fine coincidono entro 60 secondi.
- **App** (`android/`): nuovo `HealthMetricsReader.kt`. Legge con il Samsung Health Data SDK:
  - sonno con le fasi e il punteggio;
  - frequenza cardiaca (serie fine), peso e composizione corporea, ossigeno nel sangue, temperatura cutanea;
  - passi e piani come totali giornalieri calcolati da Samsung Health, punteggio energia per giorno.
- Otto permessi nuovi nella schermata, ognuno con la sua riga. I tipi senza permesso vengono saltati; un errore su un tipo non ferma il resto.
- Finestra: dal dato più recente già ricevuto meno 2 giorni (prima volta: 30 giorni). Il messaggio di stato dice quanti sonni e valori ha inviato.
- **Compilazione**: `assembleDebug` riuscito (APK in `android/app/build/outputs/apk/debug/`), con il Gradle di Android Studio.
- **Da verificare sul telefono**:
  - che Samsung Health mostri e accetti i permessi nuovi (in modalità sviluppatore dovrebbero esserci tutti);
  - che dopo "Sincronizza ora" la pagina Sonno mostri le notti dopo il 5 novembre;
  - il volume della frequenza cardiaca: la prima sincronizzazione può inviare decine di migliaia di valori (a blocchi da 5.000).

## 9. App Android Palestra
- Progetto nuovo `android-gym/` (modulo `app`, pacchetto `it.andrea.gymtracker`, nome "Palestra"), separato da HealthSync. Con il suo `gradlew`.
- **Offline**: workout, libreria esercizi, immagini e allenamenti stanno in file JSON nella memoria dell'app. Sincronizzazione con WorkManager (ogni ora su Wi-Fi, subito dopo un allenamento) e pulsante "Sincronizza": invia le sessioni non inviate con il `PUT` idempotente, poi scarica workout ed esercizi. Una sessione rifiutata dal server (es. 409) non blocca le altre.
- **Schermate**: home (allenamento in corso, workout, allenamento libero, storico con "inviato / da inviare"), impostazioni con prova connessione, modalità workout, dettaglio.
- **Modalità workout**: stesse regole del web (ordine con i superset alternati, Completa/Salta, recupero con vibrazione e ±15 s, + serie, + riscaldamento a metà peso, − serie, + esercizio, + stretching, passo dei kg 1,25/2,5/5, tocco su una serie per tornarci, termina con fatica e note, scarta).
- **Scelta tecnica**: niente Room (servirebbe KSP e dipendenze nuove); file JSON con scrittura atomica. Per un uso personale basta, ed è lo stesso formato del server.
- **Lato server**: la ricerca esercizi ora accetta `limit` fino a 1000, così l'app scarica tutta la libreria.
- **Verifiche**: `assembleDebug` riuscito; 6 unit test sulla logica (pianificazione, ordine dei superset, serie aggiunte, documento per il server).
- **Non fatto**: misure e foto dall'app (si fanno dalla dashboard); modifica dei workout dall'app.
- **Da verificare sul telefono**: tutto il flusso. In particolare: prima sincronizzazione a casa, allenamento con il Wi-Fi spento, invio al ritorno a casa e comparsa nella dashboard.

## 10. App Wear OS
- Modulo `android-gym/wear` (stesso pacchetto e stessa firma dell'app del telefono, come richiede il Wearable Data Layer). La logica della sessione è condivisa: `android-gym/shared/kotlin` (piano, archivio locale, comandi vocali, collegamento).
- **Al polso**: serie corrente, +/− ripetizioni e kg, ✓ completa, Salta, +1 serie, recupero con vibrazione, elenco esercizi toccabile, Termina. FC dal sensore dell'orologio (`TYPE_HEART_RATE`, permesso sensori), con media e massima salvate in ogni serie.
- **Offline e sincronizzazione**: sessione salvata sull'orologio; a fine allenamento va al telefono (`/gym/session`), che la salva, risponde con una conferma e la invia al server. Se il telefono non c'è, l'orologio riprova a ogni apertura. I workout arrivano dal telefono (`/gym/templates`) a ogni sincronizzazione e all'apertura dell'app.
- **Voce**: riconoscimento vocale di sistema in italiano. Comandi base interpretati sull'orologio (`Voice.kt`, 4 unit test: numeri in lettere, "e mezzo", "8 per 60"...). Il resto va all'assistente via telefono (`PhoneWearService`), che risponde con il testo; le modifiche restano da confermare in dashboard.
- **Verifiche**: `:wear:assembleDebug` riuscito; app del telefono ricompilata con il servizio per l'orologio; 10 unit test verdi in tutto.
- **Scelte e limiti**:
  - FC con il sensore di sistema invece di Health Services: nessuna dipendenza nuova; Health Services darebbe una registrazione più precisa in sessione.
  - La corona non è collegata ai valori (si usano i pulsanti +/−).
  - L'assistente dall'orologio non sa della sessione in corso sull'orologio (il server conosce solo quelle salvate sul server).
- **Da verificare sull'orologio**: installazione via ADB, permesso dei sensori, arrivo dei workout dal telefono, invio della sessione, riconoscimento vocale in italiano (dipende da cosa c'è sul Galaxy Watch).

## Aggiunte dopo i 10 punti (richieste alle 04:20)

### Carico e recupero
- `server/app/insights.py`: carico giornaliero (minuti × intensità), rapporto acuto/cronico con le zone (basso / ottimale / attenzione / rischio), prontezza 0-100 da HRV e FC nel sonno rispetto alla media dei 30 giorni e dal sonno, avvisi.
- Pagina `#/load` con i grafici (fascia verde 0,8-1,3) e card "Prontezza e carico" nella dashboard predefinita. Tool `training_load` per l'assistente; il report del coach lo usa.
- **Sui dati reali**: 13/11 rapporto 0,66 ("carico basso": l'export finisce il 5/11), prontezza 72 il 5/11 con HRV sopra la media; valori molto bassi nelle notti con 2-3 ore di sonno.

### Obiettivi nutrizionali
- Calorie, proteine in grammi o in g/kg (sul peso più recente, dalle misure o da Samsung), carboidrati, grassi, fibre. Barre di avanzamento in Pasti e nella dashboard, avviso sulle proteine sotto l'80% nei giorni di palestra (sessioni o allenamenti di forza).
- Tool `nutrition_goals` (lettura) e `set_nutrition_goals` (scrittura con conferma e annullamento).

### Backup del database
- `server/app/backup.py`: ogni notte dopo le 03:00 (o al primo avvio utile) una copia consistente in `data/backups/`; rotazione 7 giornalieri + 4 settimanali; backup manuale e ripristino (con copia di sicurezza prima) in fondo alla pagina Altri dati.
- **Su HDD**: `docker-compose.yml` monta l'HDD esterno `/mnt/backup_hdd/health-tracker` (percorso preso da `homelab/backup_manager.sh`; da Windows non ho potuto verificarlo). **Prima del deploy, su Linux**: `sudo mkdir -p /mnt/backup_hdd/health-tracker && sudo touch /mnt/backup_hdd/health-tracker/HEALTH_BACKUPS`. Senza quel file (HDD non montato) i backup ripiegano su `data/backups/` e Altri dati mostra un avviso. Altro percorso: `BACKUP_HOST_DIR` nel `.env`.

### Verifiche
- 94 test del server verdi (6 nuovi), lint di tutto il JavaScript pulito, smoke test della dashboard superato con le pagine nuove.

## Scelte fatte al posto tuo
- Un solo commit per il punto 1 invece dei due previsti: le modifiche toccano le stesse righe di `app.js`.
- Punti 3 e 4 in un solo commit, per lo stesso motivo (`main.py`, `config.py`).
- Il punto 7 è diviso in tre commit: server, interfaccia, tool dell'assistente.
- App Palestra con file JSON invece di Room, e FC dell'orologio dal sensore di sistema invece di Health Services: niente dipendenze nuove da scaricare e compilare di notte.
- La dashboard è diventata la home; Corse è su `#/runs` (i vecchi link `#/run/{id}` funzionano).
- L'MCP espone tutti i 24 tool di lettura dell'assistente (anche sonno, metriche e palestra aggiunti dopo il punto 3), nessuna scrittura.

## Prove end-to-end
Tutte su una copia del DB reale, con il server avviato in locale sulla porta 8093.

| Cosa | Esito |
|---|---|
| Domanda di lettura con qwen3:1.7b (Ollama) | Risposta corretta, 72 s su CPU |
| MCP: `initialize`, `tools/list`, `tools/call` con curl e con MCP Inspector | OK, 401 senza token |
| Report del coach con Gemini | Generato in 4 s, contenuto coerente con i dati |
| Import dell'export reale (sonno, metriche, grezzi) | 24 s, nessun errore, ripetibile |
| API di sonno e metriche sui dati reali | Valori plausibili (FC media 62-96 bpm al giorno, passi giornalieri, 15 notti negli ultimi 30 giorni) |
| Creazione di un workout chiesta a Gemini, con conferma | Esercizi trovati in italiano, workout creato |
| Immagine di un esercizio scaricata e messa in cache | OK, circa 70 KB |
| **Smoke test della dashboard** (jsdom, tutte le pagine con i dati veri) | 20 pagine su 20 senza errori; modalità Modifica della dashboard; avvio di un allenamento e "Completa" salvato sul server |
| Controllo statico di tutto il JavaScript (eslint, nomi indefiniti) | Nessun problema su circa 3.000 righe |

Chiamate a Gemini in tutta la notte: circa 10.

## Spazio disco
- Modello Ollama `qwen3:1.7b`: 1,4 GB.
- Dipendenze Gradle per l'app dell'orologio (Wear Compose, play-services-wearable): qualche centinaio di MB nella cache di Gradle.
- Tutto il resto (ambiente Python, jsdom, copia del DB) sta nella cartella temporanea della sessione, fuori dal progetto.
