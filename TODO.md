# TODO

## Backlog

- [ ] **Framework frontend, da valutare.** Oggi le pagine sono HTML composto come testo in JavaScript e messo nella pagina tutto insieme: per mostrare un dato cambiato bisogna ridisegnare la pagina intera (es. dopo una conferma dell'assistente). Con un framework reattivo i dati stanno in uno stato condiviso e si aggiornano solo i pezzi che ne dipendono (es. un pasto modificato → la sua riga, il totale del giorno, le card, il grafico).
  - **Candidati**: React, Vue, Angular, oppure alternative più leggere (es. Preact + signals, Svelte, Solid, Alpine.js). Criteri: peso, se serve una fase di build (Dockerfile), migrazione graduale accanto al codice attuale, robustezza della modalità allenamento.
  - **Migrazione**: una pagina alla volta, non tutto insieme. Prima Pasti (più stato: Registro, I miei pasti, Analisi), poi l'assistente e le proposte; la modalità allenamento per ultima.
- [ ] **Obiettivi nutrizionali predefiniti.** Senza obiettivi impostati valgono quelli di una dieta sana per un adulto medio, così la card delle calorie del giorno ha sempre una barra per ogni macro: assunzioni di riferimento UE (Reg. 1169/2011) per 2000 kcal, cioè proteine 50 g, carboidrati 260 g, grassi 70 g, più fibre 25 g (EFSA).
  - I valori dell'utente sostituiscono i predefiniti campo per campo; i campi lasciati vuoti restano predefiniti, scalati in proporzione alle calorie se l'utente ha cambiato quelle. La card dice se gli obiettivi sono predefiniti o personali.
  - Da fare sul server (`/api/food/goals`, punteggio, report, tool dell'agente e dell'MCP), non solo nell'interfaccia.
- [ ] **Colore per sezione**, da fare con la migrazione del frontend. Font, spazi, raggi, componenti e neutri restano unificati; ogni sezione cambia solo `--accent` e `--accent-soft`, impostati dal router con `data-section` sulla pagina (in entrambi i temi).
  - **Proposta di partenza**: Corsa arancio (quello di oggi), Palestra blu indaco, Pasti verde oliva/lime, Sonno viola notte, Attività teal, Altri dati blu ardesia. Da rifinire per il contrasto nei due temi.
  - **Regole**: i colori di stato (ok, errore, oltre l'obiettivo) e dei dati (macro, zone cardiache, fasi del sonno) sono globali e nessun accento li riusa. Dashboard, assistente e coach hanno l'accento neutro e ogni card porta il colore del suo modulo come piccolo segno (pallino, icona), non come sfondo.
  - Ogni modulo dichiara nome, icona e colore in un posto solo, insieme ai moduli attivabili.
- [ ] **Moduli attivabili**, da fare insieme alla migrazione del frontend. L'app resta un servizio unico (coach, report, assistente e MCP incrociano sonno, allenamenti e pasti), ma chi la forka può spegnere le aree che non gli servono.
  - Una variabile `MODULES=runs,gym,food,sleep,...` nel `.env`: per i moduli spenti non si caricano route, tool dell'agente e dell'MCP, card della dashboard.
  - Nel frontend ogni area è una cartella (`pages/<area>`, `store/<area>`) e il menu mostra solo i moduli attivi; coach e assistente lavorano con i dati che ci sono.
- [ ] **Preparare il repo pubblico su GitHub.** `.env` e `data/` non sono mai stati committati.
  - Controllare che `NIGHT_REPORT.md`, `scripts/seed_demo.py` e gli altri file non contengano dati personali, e decidere che email lasciare negli autori dei commit.
  - README per altri: cosa fa, come la uso io, come l'ho costruita con l'IA e come adattarla. Dire chiaramente cosa è su misura: dati da Samsung Health (export e app Android con SDK Samsung), database alimenti su TiDB caricato col notebook, solo italiano, un solo utente.

## Fatto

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
