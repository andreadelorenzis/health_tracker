# TODO

## Backlog

- [ ] **Obiettivi nutrizionali predefiniti.** Senza obiettivi impostati valgono quelli di una dieta sana per un adulto medio, così la card delle calorie del giorno ha sempre una barra per ogni macro: assunzioni di riferimento UE (Reg. 1169/2011) per 2000 kcal, cioè proteine 50 g, carboidrati 260 g, grassi 70 g, più fibre 25 g (EFSA).
  - I valori dell'utente sostituiscono i predefiniti campo per campo; i campi lasciati vuoti restano predefiniti, scalati in proporzione alle calorie se l'utente ha cambiato quelle. La card dice se gli obiettivi sono predefiniti o personali.
  - Da fare sul server (`/api/food/goals`, punteggio, report, tool dell'agente e dell'MCP), non solo nell'interfaccia.
- [ ] **Pasti da foto.** Oltre a testo e voce, una foto del piatto o della confezione di un prodotto: il modello riconosce alimenti e quantità stimate (o legge etichetta e valori nutrizionali della confezione), scrive da solo la descrizione e prosegue con la stessa pipeline di oggi (ricerca nel DB alimenti, log strutturato, anteprima modificabile prima di salvare). Disponibile anche dall'assistente.
- [ ] **Moduli attivabili sul server.** L'app resta un servizio unico (coach, report, assistente e MCP incrociano sonno, allenamenti e pasti), ma chi la forka può spegnere le aree che non gli servono.
  - Fatto nel frontend nuovo: Impostazioni → Moduli toglie la sezione dal menu e le sue card dalla dashboard, solo su quel dispositivo.
  - Da fare: una variabile `MODULES=runs,gym,food,sleep,...` nel `.env`, letta da `/api/config`: per i moduli spenti non si caricano route, tool dell'agente e dell'MCP, e il frontend parte da quella lista.
- [ ] **Togliere il frontend vecchio** quando il nuovo ha girato abbastanza: `server/web/*.js` e `style.css`, il ponte in `nx/main.js` e la sezione Sviluppo delle Impostazioni.
- [ ] **Preparare il repo pubblico su GitHub.** `.env` e `data/` non sono mai stati committati.
  - Controllare che `NIGHT_REPORT.md`, `scripts/seed_demo.py` e gli altri file non contengano dati personali, e decidere che email lasciare negli autori dei commit.
  - Pulizia per non esporre dati sensibili: cercare in tutta la cronologia git (non solo nei file attuali) chiavi API, token, email, nomi, coordinate GPS, export di salute e db. Se esce qualcosa, pubblicare da un repo nuovo con cronologia pulita invece di riscriverla.
  - Togliere ciò che è cablato per me (fuso orario, nomi, integratori, obiettivi) o spostarlo nel `.env`/impostazioni.
  - README per altri: cosa fa, come la uso io, come l'ho costruita con l'IA e come adattarla. Dire chiaramente cosa è su misura: dati da Samsung Health (export e app Android con SDK Samsung), database alimenti su TiDB caricato col notebook, solo italiano, un solo utente.
  - README con screenshot e GIF di tutte le sezioni a grafici pieni, presi da un'istanza con dati fittizi realistici (`scripts/seed_demo.py` da estendere a tutti i moduli), più installazione in un comando (`docker compose up`) e licenza.
- [ ] **Da valutare: altri dispositivi oltre a Samsung.** Importazione da Garmin, Amazfit/Zepp e altri smartwatch, direttamente o tramite Health Connect, Strava o file FIT/GPX. Fare quelli fattibili e per gli altri preparare un'interfaccia di importazione documentata, così possono contribuire gli utenti.

## Fatto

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
