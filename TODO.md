# TODO

## Backlog

- [ ] **Pasti da foto.** Oltre a testo e voce, una foto del piatto o della confezione di un prodotto: il modello riconosce alimenti e quantità stimate (o legge etichetta e valori nutrizionali della confezione), scrive da solo la descrizione e prosegue con la stessa pipeline di oggi (ricerca nel DB alimenti, log strutturato, anteprima modificabile prima di salvare). Disponibile anche dall'assistente.
- [ ] **Pasti con provider configurabile e modello locale.** Gemini free è spesso non disponibile. Oggi i pasti chiamano direttamente `google.genai` in `food/llm.py` (parsing con function calling su `search_food_db`, trascrizione audio), `food/day.py` (divisione in pasti) e `food/groups.py` (gruppi alimentari), e `food/__init__.py` richiede `GEMINI_API_KEY`. Farli passare dai provider dell'assistente (`agent/providers/`, con `openai_compat` per Ollama), aggiungendo l'output strutturato con schema.
  - Modello locale sulla RTX 3060 (12 GB): Qwen3-VL 8B come base (accetta immagini, utile per i pasti da foto), in alternativa Qwen3-VL 30B-A3B con offload in RAM; provarlo sui pasti tipici prima di adottarlo.
  - Voce: trascrizione locale con `faster-whisper` (small/medium int8), dato che i modelli vision non gestiscono l'audio.
- [ ] **Da valutare: app mobile local-first (v2).** Da decidere dopo il lancio della versione attuale, in base all'interesse. Oggi servono server, Docker, `.env` e una chiave API: va bene per chi fa self-hosting, non per chi arriva dai video. Un'app installabile dal Play Store toglie questo ostacolo e permette prova, freemium e sblocco a pagamento.
  - Struttura: app autonoma con i dati sul telefono (Health Connect al posto del solo SDK Samsung, quindi anche altri orologi); il server attuale resta facoltativo e open source per sincronizzazione, dashboard sul computer, MCP e modelli locali; in futuro un cloud a pagamento per IA e sincronizzazione senza gestire niente.
  - Nodi da sciogliere: chiamate all'IA (chiave dell'utente o piccolo server intermediario a pagamento), DB alimenti al posto di TiDB (Open Food Facts, servizio online o subset nell'app), backup (backup Android, export, Drive), iPhone (Flutter/Kotlin Multiplatform + Apple Health).
  - Lavoro: riscrivere in Kotlin (o nel framework scelto) la logica Python del server e il frontend.
- [ ] **Rendere pubblico il repo (prima versione pubblica, `v0.9.0-beta.1`).** Si tiene questo repo, con la sua storia.
  - **Riscrivere l'email dei commit** con `git filter-repo` (Gmail → `54160444+andreadelorenzis@users.noreply.github.com`) e fare il force push; da qui in avanti i commit di questo repo usano già la noreply. Poi su GitHub: Settings → Emails → "Block command line pushes that expose my email".
  - **Renderlo pubblico** da Settings del repo, controllare che la release `data-2026.11.25` si scarichi senza token (poi togliere `GITHUB_TOKEN` dal `.env`) e pubblicare la release `v0.9.0-beta.1` con il CHANGELOG.
  - **Interfaccia in inglese**: decidere se con l'italiano come seconda lingua è della prima versione o della successiva (README e `.env.example` sono già in inglese).
  - **Installazione semplice**: immagine Docker già pronta su GitHub Container Registry, `docker compose up` senza build.
  - **Test automatici con GitHub Actions** (pytest del server e test dell'app dell'orologio), con il badge nel README.
  - **Sicurezza**: guida per raggiungerla da fuori casa (Tailscale/WireGuard) o esporla dietro HTTPS (Caddy), visto che c'è un solo token e i dati sono sanitari. Oggi il README dice solo di non esporla.
  - **Pasti senza DB alimenti**: la stima della sola IA quando il DB manca o è ancora in download (oggi l'analisi resta spenta).
  - **Dati non Samsung**: importazione da file (GPX/FIT, export di Strava e Garmin) per chi non ha Samsung; controllare la licenza dell'SDK Samsung prima di distribuire un APK già compilato.
- [ ] **Da valutare: altri dispositivi oltre a Samsung.** Importazione da Garmin, Amazfit/Zepp e altri smartwatch, direttamente o tramite Health Connect, Strava o file FIT/GPX. Fare quelli fattibili e per gli altri preparare un'interfaccia di importazione documentata, così possono contribuire gli utenti.
- [ ] **Salute mentale.** Nuovo modulo per tracciare giorno per giorno come sto di testa, così da poterlo correlare con i dati di salute (sonno, alimentazione, allenamenti, carico).
  - **Umore**: registrazione quotidiana dell'umore.
  - **Prestazioni mentali**: tracciamento giornaliero delle prestazioni mentali.
  - **Correlazioni**: confronto con le altre sezioni, disponibile anche per assistente, coach e MCP.

## Fatto

- [x] (29/11) **Allenamento condiviso tra web app e orologio.** «▶ Continua» sulla home dell'orologio riprende l'allenamento iniziato dalla web app dall'esercizio esatto (`cur_ex` salvato sul server). Durante l'allenamento le modifiche passano da sole nei due sensi: la web app guarda la revisione della sessione ogni 3 s, l'orologio chiede al telefono ogni 5 s (`/gym/poll`); una copia vecchia non riporta «da fare» le serie fatte sull'altro dispositivo. Sull'orologio c'è anche lo storico degli ultimi 15 allenamenti, con lo stesso riepilogo di fine allenamento.
- [x] (25/11) **Preparazione al rilascio pubblico**: licenza AGPL v3; frontend vecchio, ponte e sezione Sviluppo tolti; `NIGHT_REPORT.md` tolto; pacchetti Android rinominati in `io.github.andreadelorenzis.*` (le app già installate vanno reinstallate e riconfigurate); backup di default in `data/backups` (`BACKUP_HOST_DIR` per un altro disco); README e `.env.example` in inglese, senza i riferimenti a casa (Portainer, HDD, homelab); dati demo per tutte le sezioni (`scripts/seed_demo.py`) e screenshot/GIF in `docs/screenshots/` (`scripts/screenshots.py`); URL dei pacchetti dati in `.env.example`. `android-gym/` è solo una cartella vuota di Android Studio, non nel repo: si può cancellare.
- [x] (25/11) **DB alimenti locale** al posto di TiDB e **download al primo avvio** di DB e immagini degli esercizi, con checksum e rename atomico (`v0.1.0-alpha.1`, release dati `data-2026.11.25`).
- [x] (23/11) **Moduli sul server**: Attività, Corse, Palestra, Sonno e Pasti si accendono e spengono da Impostazioni → Moduli, dall'assistente (`set_modules`) o con `PUT /api/modules`, e la scelta vale per tutti i dispositivi. Un modulo spento sparisce da menu e dashboard e i suoi tool non vanno più ad assistente, coach e MCP; dati, importazione e API restano. Valore iniziale dalla variabile `MODULES` del `.env`.
- [x] (23/11) **Obiettivo «Dieta sana (default)»**: senza obiettivi valgono i riferimenti UE (2000 kcal, proteine 50 g, carboidrati 260 g, grassi 70 g, fibre 25 g), calcolati sul server; i valori impostati li sostituiscono campo per campo, gli altri si scalano sulle calorie. Nel punteggio le calorie predefinite non contano, le proteine sì (0,8-1,6 g/kg).
- [x] (23/11) **Analisi dei pasti separata dalla scrittura**: `analyze_meal_text` (sola lettura) esegue il loop di Gemini e restituisce le voci; `log_meal`, `add_to_meal`, `log_day_meals`, `save_meal_template` e `update_saved_meal` accettano solo voci strutturate, con valori presi dal server dall'id (`food/lookup.py`), anche scelte con `search_food` quando Gemini è giù. Le voci che Gemini non trova nel DB diventano stime dell'IA (`source: "ai"`) con l'etichetta «valori stimati».
- [x] (23/11) Analisi dei pasti interrotta con un messaggio chiaro quando Gemini è sovraccarico o ha raggiunto i limiti, invece di proseguire con ripieghi.
- [x] (23/11) Sonno inserito a mano (etichetta «stimato»), trascinamento di un alimento da un pasto all'altro, grafico delle calorie in Analisi.
- [x] (21/11) **Frontend nuovo** in Preact + signals + htm, senza build (librerie con versione fissa in `server/web/nx/vendor/`, font in locale). Tutte le pagine riscritte, con dati che si aggiornano senza ridisegnare la pagina (anche dopo una conferma dell'assistente), colore per sezione, elenchi paginati, grafici SVG senza Chart.js. Il frontend vecchio resta raggiungibile da Impostazioni → Sviluppo (modalità debug) per il confronto.
- [x] (17/11) Correggere i valori per 100 g di una voce di un pasto, sia dall'assistente sia dall'editor ✏️ dello storico.
- [x] (18/11) L'analisi dei pasti gira in background sul server: ricaricando la pagina o cambiando scheda continua, e il client la riprende dal punto in cui è arrivata. Anche le correzioni dell'anteprima restano sul server.
- [x] (18/11) Tipo, giorno e ora di ogni pasto modificabili nell'anteprima dopo l'analisi.
- [x] (18/11) Alimenti a pezzi mostrati come «1 pz (≈118 g)»; le misure di casa (cucchiai, tazze) diventano grammi stimati. Corretti anche i dati vecchi.
- [x] (18/11) **I miei pasti**: pasti salvati (da zero, con una frase o dallo storico con ☆), catalogo diviso in Alimenti e Integratori, registrazione con un tocco scegliendo pasto e giorno, anche dall'assistente.
- [x] (18/11) Integratori con nome, unità e dose fissi da ora in poi (lo storico resta com'è); chip «Integratori di oggi» per registrarli con un tocco.
- [x] (18/11) Gruppi alimentari per ogni voce (assegnati dall'IA, con backfill dello storico) e tipo di obiettivo (dimagrire, mantenere, massa).
- [x] (18/11) Scheda **Analisi**: medie contro obiettivo e periodo prima, andamento settimanale e mensile dei macro, calorie per tipo di pasto, alimenti e pasti più frequenti, calendario degli integratori.
- [x] (18/11) **Punteggio dell'alimentazione** settimanale: metà sano (HEI-2020, AHEI, DQI-I) e metà obiettivo (calorie, proteine in g/kg, andamento del peso, costanza).
- [x] (18/11) **Report IA settimanale dell'alimentazione**, come quello del coach.
- [x] (18/11) **Proposte di modifica dall'MCP** (`MCP_PROPOSALS`, spento di default): approvate solo dalla dashboard, con un popup a tab.
