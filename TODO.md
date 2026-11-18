# TODO

## Backlog

- [ ] Oltre alla modifica del singolo pasto, poter spostare in un colpo solo tutti i pasti di un giorno a un'altra data, sia nello storico sia nell'anteprima dopo l'analisi.
- [ ] Fibre a zero alla fonte. Oggi si correggono a mano (o con l'assistente) i valori per 100 g della voce; da sistemare nei dati.
  - **Cause**:
    - molti prodotti di Open Food Facts non dichiarano le fibre (in UE sono facoltative in etichetta). Il 16/11 pane, yogurt, insalata, mais, mela e verdure non avevano il campo in `food.parquet`;
    - il caricamento su TiDB (`food_tracker/data_upload_tidb.ipynb`) trasforma il dato mancante in 0 (`COALESCE(..., 0.0)` per Open Food Facts, `or 0` per FDC), quindi «sconosciuto» non si distingue da «zero». Il 61,5% del dataset (1,9 milioni di prodotti su 3,1) ha fibre = 0;
    - per gli alimenti generici la ricerca sceglie prodotti a marchio di Open Food Facts poco compilati (completezza 0,27–0,57) invece delle voci FDC generiche, che hanno le fibre (es. «Mela» → un codice a barre invece di «Apples, raw»).
  - **Correzioni**:
    - ricaricare TiDB con `NULL` quando le fibre mancano; nell'app mostrare «—» o una stima dell'IA segnata come stimata, invece di contare 0;
    - per gli alimenti senza marca preferire le voci FDC generiche, e usare Open Food Facts quando c'è una marca;
    - nel frattempo, il catalogo personale (I miei pasti → Alimenti) con i valori corretti per gli alimenti abituali (viene cercato per primo).
  - **Tampone attivo dal 17/11**: per le voci del DB con fibre a 0, l'analisi le fa stimare a Gemini senza ricerca (`_fill_fiber` in `server/app/food/llm.py`). Da rivedere o togliere dopo il ricaricamento con `NULL`.
- [ ] Valori della carne: «fettine di manzo» ha preso 193 kcal e 13 g di grassi per 100 g (valori da macinato), invece di circa 125 kcal e 4 g per un taglio magro. Questione di dati, come le fibre.
- [ ] **Framework frontend, da valutare.** Oggi le pagine sono HTML composto come testo in JavaScript e messo nella pagina tutto insieme: per mostrare un dato cambiato bisogna ridisegnare la pagina intera (es. dopo una conferma dell'assistente). Con un framework reattivo i dati stanno in uno stato condiviso e si aggiornano solo i pezzi che ne dipendono (es. un pasto modificato → la sua riga, il totale del giorno, le card, il grafico).
  - **Candidati**: React, Vue, Angular, oppure alternative più leggere (es. Preact + signals, Svelte, Solid, Alpine.js). Criteri: peso, se serve una fase di build (Dockerfile), migrazione graduale accanto al codice attuale, robustezza della modalità allenamento.
  - **Migrazione**: una pagina alla volta, non tutto insieme. Prima Pasti (più stato: Registro, I miei pasti, Analisi), poi l'assistente e le proposte; la modalità allenamento per ultima.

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
