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
| `android/` | App HealthSync per il telefono (`app`) e app Palestra per l'orologio (`wear`), in Kotlin: da aprire con Android Studio |
| `data/` | Database SQLite (`health.db`), montato nel container |
| `scripts/seed_demo.py` | Genera corse finte per provare la dashboard |
| `scripts/food_db/` | Crea il DB alimenti locale (`foods.db`) e il pacchetto da pubblicare |
| `scripts/exercise_images/` | Crea il pacchetto delle immagini degli esercizi |

## Avvio del server

```bash
cp .env.example .env    # poi imposta INGEST_TOKEN con un valore casuale
docker compose up -d --build
```

La dashboard è su **http://<ip-del-pc>:8090** (la porta si cambia con `HOST_PORT` nel file `.env`; la 8000 è già usata da Portainer).

### Dati scaricati al primo avvio
Il DB alimenti e le immagini degli esercizi non sono nel repository né nell'immagine Docker. Al primo avvio, se mancano, il server li scarica in background dagli indirizzi `FOOD_DB_URL` ed `EXERCISE_IMAGES_URL` del file `.env`. L'avanzamento si vede in **Impostazioni → Dati scaricati**.

- Accanto a ogni file deve esserci il suo checksum (stesso indirizzo + `.sha256`, formato di `sha256sum`), oppure lo si fissa con `FOOD_DB_SHA256` / `EXERCISE_IMAGES_SHA256`.
- Il file scaricato resta come `.part` finché il checksum non torna. Il DB si decomprime in `foods.db.tmp` e diventa `foods.db` con un rename solo dopo il controllo; le immagini si estraggono in `data/exercises.tmp/` e il segno `data/exercises/.complete` si scrive per ultimo. Un download interrotto non lascia quindi mai un DB a metà: al riavvio riprende dal punto in cui era (se il server lo permette) o ricomincia.
- Se il checksum non torna il file si scarta e si riprova al riavvio successivo. Serve spazio libero per circa 2,8 volte il pacchetto del DB (3,5 GB), il server lo controlla prima di partire.
- **Release GitHub**: gli URL sono quelli degli asset, `https://github.com/<utente>/<repo>/releases/download/<tag>/foods.db.gz` (il `.sha256` è un asset accanto). Se il repository è privato serve `GITHUB_TOKEN`, un token fine-grained con accesso in sola lettura a *Contents* di quel repository: il server usa l'API di GitHub e segue il redirect all'indirizzo firmato senza inviargli il token.
- `AUTO_DOWNLOAD=false` spegne i download: i file si possono mettere a mano (il DB con `docker cp foods.db health-tracker:/food-db/`). Quelli già presenti non si riscaricano.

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

L'import prende tutti gli allenamenti (corse, camminate anche automatiche, altri allenamenti) e **tutto il resto dell'export**: sonno con le fasi, frequenza cardiaca, HRV, respirazione, passi, piani, calorie, peso, punteggio energia e ogni altro dataset. Si può ripetere senza creare duplicati. Sul mio export (80 giorni) impiega circa 25 secondi e il database cresce di circa 40 MB. Un'attività che arriva sia dall'export sia dall'app viene unita in una sola, se inizio e fine coincidono entro ±60 s.

## App Android (HealthSync)

1. **Samsung Health Data SDK**: scaricalo da [developer.samsung.com](https://developer.samsung.com/health/data/overview.html) (serve un account Samsung) e copia `samsung-health-data-api-1.1.0.aar` in `android/app/libs/`. Il file è escluso da git per la licenza Samsung. Con una versione diversa, aggiorna il nome in `android/app/build.gradle.kts`.
2. **Modalità sviluppatore di Samsung Health**: Samsung Health → Impostazioni → Informazioni su Samsung Health → Modalità sviluppatore (Samsung Health Data SDK) → attiva la lettura dati. Senza, Samsung Health rifiuta l'accesso: un'app personale non approvata da Samsung funziona solo così.
3. Apri la cartella `android/` con Android Studio. Se ti propone di aggiornare AGP o le dipendenze, accetta pure.
4. Compila e installa sul telefono: Run ▶ con il debug USB attivo, oppure *Build → Build APK(s)*.
5. Nell'app:
   - **Concedi permessi**: la schermata di Samsung Health. Abilita gli allenamenti e i relativi percorsi (per le mappe), e poi sonno, frequenza cardiaca, passi, peso, ossigeno, temperatura cutanea, piani e punteggio energia per le sezioni Sonno e Altri dati. Quelli che non concedi vengono semplicemente saltati.
   - **Server**: URL `http://<ip-pc>:8090` e il token `INGEST_TOKEN` del file `.env`, poi *Prova connessione*.
   - **Sincronizza ora** per la prima sincronizzazione (ultimi 30 giorni). Dopo, la sincronizzazione parte da sola appena il telefono torna su un Wi-Fi (dopo essere passato ai dati mobili) e ogni 30 minuti mentre è sul Wi-Fi. Su Xiaomi/MIUI concedi a HealthSync **Avvio automatico** (Sicurezza → Autorizzazioni → Avvio automatico) e **Risparmio batteria → Nessuna restrizione**, altrimenti il sistema la blocca in background. Oltre agli allenamenti invia sonno (con le fasi) e metriche: si uniscono a quelli dell'export senza doppioni.

## Dashboard

La home (`#/`) è una dashboard di card con i dati principali: km della settimana, allenamento della settimana, ultima notte, calorie di oggi, metriche a scelta con l'andamento, report del coach, volume settimanale, record, domanda veloce all'assistente e altre.

Con **Modifica** si aggiungono card dal catalogo, si tolgono, si riordinano (trascinandole o con le frecce), si rinominano, si cambia la larghezza e, per la card "Metrica a scelta", la metrica e il periodo. **Ripristina predefinita** torna al layout iniziale. Il layout è salvato sul server, quindi telefono e PC vedono la stessa dashboard. Le card di dati non ancora presenti (per esempio il sonno prima del primo import) non compaiono.

### Moduli

Attività, Corse, Palestra, Sonno e Pasti si accendono e si spengono da Impostazioni → Moduli, dall'assistente (`set_modules`, con conferma) o con `PUT /api/modules`. La scelta è salvata sul server e vale per tutti i dispositivi: un modulo spento sparisce dal menu e dalla dashboard, e i suoi tool non vengono più dati all'assistente, al coach e all'MCP (il report dell'alimentazione non si genera più da solo con i Pasti spenti). I dati restano, l'importazione continua e le API rispondono ancora, quindi riaccendendolo torna tutto com'era. Finché non si sceglie nulla valgono i moduli della variabile `MODULES` del `.env` (vuota = tutti).

## Carico e recupero

La pagina `#/load` (dalla card "Prontezza e carico" della dashboard) stima ogni giorno:

- **Carico**: minuti × intensità di ogni allenamento (metodo sRPE). L'intensità è la fatica percepita della sessione di palestra se c'è, altrimenti viene dalla FC media rispetto a `HR_MAX`, altrimenti da un valore tipico per il tipo di attività (le camminate automatiche valgono poco).
- **Rapporto acuto/cronico**: carico degli ultimi 7 giorni diviso la media settimanale delle ultime 4 settimane. Tra 0,8 e 1,3 il carico è in linea con le settimane precedenti; sopra 1,5 il rischio di sovraccarico cresce; sotto 0,8 è una fase di scarico.
- **Prontezza** (0-100): HRV e FC nel sonno della notte rispetto alla tua media dei 30 giorni prima, più la durata del sonno rispetto a 7 ore e mezza.
- **Avvisi**: carico molto sopra la media, prontezza bassa per più giorni, HRV sotto la media per più notti.

Sono stime semplici, non dati medici. L'assistente le legge con il tool `training_load` e il report del coach le usa.

## Attività

La sezione **Attività** (`#/activities`) mostra tutti gli allenamenti: corse, camminate rilevate in automatico dall'orologio, allenamenti di forza, "altro allenamento" e così via. La pagina **Corse** (`#/runs`) mostra solo le corse, e solo le corse contano per i record personali.

Le sessioni più corte di `MIN_ACTIVITY_S` secondi (default 60: allenamenti avviati e annullati) restano nel database ma non compaiono in liste, statistiche e record. La casella **brevi** della pagina Attività le mostra di nuovo.

- **Grafico**: il tempo di allenamento con i tab **Giorni** (14 giorni), **Settimane** (12) e **Mesi** (12), con le frecce per andare indietro nel tempo. La linea tratteggiata è la media, l'etichetta "max" è il periodo con più allenamento.
- **Metriche**: il tempo totale e, sotto, distanza, calorie, durata media di un allenamento e numero di sessioni.
- **Filtri**: toccando una barra si vedono solo le attività di quel giorno, settimana o mese. Il menu a tendina filtra per tipo e mostra solo i tipi presenti nei dati.
- **Calendario** (icona in alto a destra): un mese alla volta, con il colore più intenso nei giorni con più allenamento. Toccando un giorno se ne vedono le attività. Il pulsante **Oggi** torna al giorno corrente.

Lo storico arriva dall'import dell'export Samsung (vedi sopra), le attività nuove dall'app HealthSync.

**Dettaglio di una corsa**: mappa, frequenza cardiaca con le zone, passo, **cadenza campione per campione**, splits, altitudine e i migliori tempi della corsa, con il badge 🏆 Record / 🥈 2° / 🥉 3° tempo quando sono tra i tuoi migliori di sempre su quella distanza. Sotto:
- **Tecnica di corsa**: rigidità, tempo di contatto, tempo di volo, oscillazione verticale, regolarità e asimmetria, con la media, il giudizio dell'orologio (da migliorare / nella media / ottimo), la quota di tempo per giudizio e l'andamento durante la corsa;
- **Altre metriche**: passi totali, VO2max, sudore perso, cadenza massima, passo più veloce, FC minima e a riposo, soglie aerobica e anaerobica, quote, tratti in salita e discesa, potenza.

La tecnica di corsa, il VO2max, il sudore perso e le soglie arrivano **solo dall'export** (il Samsung Health Data SDK usato da HealthSync non li espone); cadenza campione per campione e le altre metriche arrivano anche con la sincronizzazione.

## Palestra

La sezione **Palestra** (`#/gym`) è un workout tracker completo:

- **Programmi**: allenamenti salvati, fatti di blocchi (serie classiche, superserie, circuiti a giri, EMOM, AMRAP, intervalli). Ogni esercizio ha le sue serie con tipo (riscaldamento, normale, drop set, a cedimento, max ripetizioni), ripetizioni o intervallo (8-12), kg e secondi. Nel costruttore blocchi, esercizi e serie si riordinano trascinando la maniglia ⠿.
- **Allenamento** (`#/gym/session`): ogni blocco è una card con i suoi esercizi; i blocchi si aggiungono (in fondo), si rinominano (✎) e si eliminano (✕). L'esercizio corrente è aperto: una riga per serie (ripetizioni e kg modificabili riga per riga, oppure su tutte con la riga «Tutte»), ✓ per completare la serie attiva, ＋ per aggiungerne una, ✕ per eliminarla, ⠿ per riordinarle. Si passa all'esercizio successivo solo con **Esercizio completato** (le serie non fatte restano come saltate). Gli esercizi ancora da fare si aprono e si impostano allo stesso modo, ma senza i pulsanti di completamento; quelli completati si aprono in sola lettura. Nelle superserie e nei circuiti, dopo ogni serie si passa all'esercizio successivo del blocco. **Allenamento libero**: si parte da una card vuota e si aggiungono gli esercizi man mano. Durante l'allenamento il pulsante dell'Assistente IA non c'è, per non coprire «Termina».
  - **Recupero**: dopo ogni serie completata, in alto compare un cronometro che resta in vista scorrendo la pagina e riparte a ogni ✓. Il recupero effettivo (dal completamento precedente) si salva su ogni serie e si vede nello storico. Se ti dimentichi di premere ✓ e il recupero risulta più lungo, **−10 s** toglie 10 secondi a ogni tocco (non si scende sotto zero).
  - **✎ Cambia**: sostituisce l'esercizio con un altro della libreria, tenendo le serie. C'è anche nel costruttore dei programmi.
  - **Esercizio libero**: se nella scelta dell'esercizio la ricerca non trova quello che fai, «＋ Crea “testo cercato”» lo crea (muscolo facoltativo) e lo aggiunge subito.
  - **Se il browser si chiude o si blocca**: ogni modifica va subito al server, e una copia resta nel telefono. Se il server non la riceve (niente Wi-Fi, server spento), in alto compare «modifiche non ancora inviate» e la dashboard riprova ogni 20 secondi; riaprendo la pagina riparte dalla copia nel telefono e la invia.
- **Salvare la struttura nel programma**: le modifiche durante l'allenamento cambiano la sessione. Il pulsante **Salva programma** si attiva quando esercizi, serie, ripetizioni o pesi sono diversi dal programma di partenza e lo aggiorna subito (per un allenamento libero ne crea uno nuovo). A fine allenamento, se c'è qualcosa di cambiato, la dashboard chiede se salvarlo. È l'unica modifica ai programmi permessa durante un allenamento: per il resto il server le rifiuta, anche dall'assistente.
- **Esercizi**: libreria di 876 esercizi da [free-exercise-db](https://github.com/yuhonas/free-exercise-db) (pubblico dominio, Unlicense), con due immagini ciascuno e le istruzioni in inglese. I circa 270 più comuni hanno il nome italiano; la ricerca funziona in italiano e in inglese. Le immagini (1.746, circa 100 MB) arrivano tutte insieme al primo avvio se `EXERCISE_IMAGES_URL` è impostato (vedi **Dati scaricati al primo avvio**) e restano in `data/exercises/`; senza, ognuna si scarica da GitHub la prima volta che apri l'esercizio, sempre dalla stessa versione di free-exercise-db. Il pacchetto si crea con `python scripts/exercise_images/build_pack.py --out-dir release/`. Il dataset non ha video: c'è un link "Cerca video" e puoi salvare il link di un tutorial. Puoi creare esercizi personalizzati, anche al volo dalla scelta dell'esercizio. Gli affondi bulgari si trovano cercando «bulgaro».
- **Storico e progressi**: per ogni allenamento serie con obiettivo, fatto e recupero, e la fatica percepita (anche nell'elenco e nella card della Dashboard); volume per settimana, serie per gruppo muscolare, record personali (1RM stimato con la formula di Epley), storico di ogni esercizio con il grafico.
- **Attività**: un allenamento terminato diventa un'attività di tipo «Palestra», con il nome della sessione come titolo. Con l'app Palestra dell'orologio ha gli stessi dati di un «Altro allenamento» di Samsung Health: durata senza pause, FC media e massima, grafico, tempo nelle zone, calorie. Non serve avviare anche l'allenamento di Samsung Health.
  - Se l'orologio ha registrato comunque un «Altro allenamento» o un allenamento con i pesi, la sessione si collega a quello quando i due si sovrappongono per almeno l'80% del più lungo. Vale sia se la palestra parte prima sia se parte dopo. Una camminata rilevata durante l'allenamento non si collega.
  - L'attività collegata diventa «Palestra» e resta così anche quando l'orologio la risincronizza. Tiene i dati di Samsung; battito e calorie dell'app Palestra riempiono solo quelli che mancano.
  - Ogni serie riceve FC media e massima dai campioni dell'attività.
- **Misure e foto**: peso, % grasso e circonferenze con l'andamento; foto e video di progresso con confronto affiancato. **Foto e video sono privati**: stanno in `data/media/progress/`, si vedono solo con il token (anche in lettura) e non sono accessibili né all'assistente né all'MCP.

L'assistente può fare tutto quello che fa l'interfaccia (creare e modificare programmi, avviare l'allenamento, segnare serie, aggiungere esercizi, terminare, registrare misure), sempre con la conferma. Quando c'è un allenamento in corso lo sa, e le richieste di modifica riguardano la sessione.

Sul telefono la palestra si usa dalla dashboard nel browser: non c'è un'app apposta.

### App per l'orologio (Galaxy Watch, Wear OS)
Il modulo `android/wear` è l'allenamento al polso. Gli esercizi si decidono solo nel builder della dashboard: sull'orologio si cambiano numero di serie, ripetizioni e kg, e al telefono va solo l'allenamento registrato. I programmi non cambiano mai dall'orologio.

- **Home**: i programmi arrivati dal telefono. Toccandone uno si apre la sua pagina con il nome, il numero di esercizi e tre pulsanti:
  - **▶** avvia l'allenamento;
  - **Obiettivi** (matita): serie, ripetizioni e kg di ogni esercizio. Restano solo sull'orologio e valgono quando avvii quel programma; «Ripristina» torna ai valori del programma;
  - **Impostazioni** (ingranaggio): vibrazione a fine serie, schermo sempre acceso, avviso con vibrazione quando il battito supera una soglia. Valgono per tutti i programmi.
- **Allenamento**, schermate a scatto:
  - **sopra**: il riepilogo con tutti gli esercizi (attivo e completati in evidenza); toccandone uno si vedono serie, ripetizioni, peso e battito;
  - **all'avvio** (e ogni volta che torni sull'app): l'esercizio attivo con la serie («Serie 2 di 4») e l'obiettivo della serie (ripetizioni × kg), ✓ per completare la serie, ↶ per annullare, » per passare all'esercizio successivo. ↶ sulla prima serie torna all'esercizio precedente (anche dopo un » premuto per sbaglio);
  - **sotto**: un esercizio da fare per schermata;
  - la ✎ accanto alle serie apre la rotella del numero di serie, poi l'elenco delle serie: toccandone una si cambiano ripetizioni e kg con le rotelle;
  - **sopra l'esercizio attivo**: la pagina **Dati**, come nell'app Allenamento di Samsung Health: durata senza pause, battito colorato per zona (Z1–Z5, con la FC massima impostata nella dashboard), calorie, FC media e massima;
  - battito e durata sempre visibili in alto; FC media e massima si registrano per ogni serie;
  - **indietro mette in pausa**, con **Termina** e **Riprendi**, come per la corsa;
  - **attività in corso** di Wear OS: durante l'allenamento l'icona sul quadrante riporta all'app.
- **Riepilogo finale** (dopo Termina): tempo totale, FC media e massima, calorie, grafico del battito, tempo nelle zone, esercizi fatti con le serie.
- **Misure**: battito e calorie arrivano da Health Services, con un allenamento «pesi» come quello di Samsung Health. Se un'altra app ha già un allenamento in corso, l'app Palestra non lo interrompe: legge il battito dal sensore, senza calorie. Le calorie richiedono il permesso «Attività fisica», chiesto al primo avvio.

Come funziona il collegamento:

- **Il ponte è HealthSync**: l'app dell'orologio ha lo stesso applicationId di HealthSync (`it.andrea.healthsync`) ed è nello stesso progetto `android/`, quindi si parlano con il Wearable Data Layer. All'apertura l'orologio chiede a HealthSync i programmi e l'eventuale allenamento in corso sul server (si può iniziare dalla dashboard e continuare al polso).
- **Ogni modifica** fatta sull'orologio arriva al telefono, che la salva sul server (`PUT /api/gym/sessions/{uuid}`, idempotente). Se il server non è raggiungibile (es. in palestra senza VPN), HealthSync tiene l'ultima versione di ogni allenamento e riprova da solo quando torna la rete, oppure con «Invia ora» nella card **Palestra sull'orologio**.
- **Offline**: l'allenamento resta sull'orologio anche senza telefono vicino e parte appena il telefono torna collegato. Se il telefono non risponde, l'orologio riprova da solo con attese crescenti, anche dopo un riavvio, e appena riceve un messaggio da HealthSync.
- **Se l'app si chiude all'improvviso**: serie e pause sono già salvate sull'orologio a ogni modifica, il battito ogni 5 s, le calorie ogni 30 s. Android riavvia il servizio e l'allenamento riprende: se l'allenamento di Health Services è ancora attivo le calorie proseguono, altrimenti ne parte uno nuovo che si somma. Riaprendo l'app si torna all'esercizio attivo.
- **Cosa viaggia**: durante l'allenamento, a ogni modifica, la sessione con durata e calorie. A fine allenamento anche il battito (un punto ogni 5 s), che sul server diventa il grafico e le zone dell'attività. Battito e calorie restano sull'orologio finché il server non conferma di aver salvato la sessione completata.
- **Installazione**: compila con Android Studio (progetto `android/`, configurazioni `app` e `wear`) oppure `./gradlew :app:assembleDebug :wear:assembleDebug`. Le due app vanno compilate sullo stesso PC (stessa chiave debug), altrimenti non si parlano. Sull'orologio attiva Opzioni sviluppatore → Debug ADB e Debug wireless, associa il PC (`adb pair <ip>:<porta-associazione>`), poi `adb connect <ip>:<porta>` e `adb -s <ip>:<porta> install -r android/wear/build/outputs/apk/debug/wear-debug.apk`. Al primo avvio concedi frequenza cardiaca e notifiche.

## Sonno

La sezione **Sonno** (`#/sleep`) mostra l'ultima notte registrata (durata, orari, punteggio, fasi con l'ipnogramma), le ultime 30 notti divise per fase, le medie a 7 e 30 notti, la regolarità degli orari e l'elenco di tutti i sonni, pisolini compresi. Una notte è attribuita al giorno del risveglio.

## Altri dati

La sezione **Altri dati** (`#/data`) raccoglie tutto quello che arriva da Samsung Health oltre ad allenamenti e sonno:

- **Metriche**, raggruppate per categoria (cuore, attività, corpo, sonno e recupero): frequenza cardiaca, HRV, FC e HRV nel sonno, passi, distanza, piani, calorie, tempo attivo, peso e composizione corporea, respirazione, punteggio energia, indice AGEs e altre. Ogni metrica ha il suo grafico con il periodo a scelta (7, 30, 90 giorni, 1 anno, tutto) e la tabella dei valori.
- **Dati grezzi**: le righe originali di tutti i file dell'export, con tutte le colonne, sfogliabili per dataset. Niente viene scartato, tranne preferenze, badge e dati social.

L'assistente legge sonno e metriche con tool dedicati (`sleep_summary`, `metric_series`...) e i dati grezzi con `query_sql`.

## Pasti

La sezione **Pasti** della dashboard (`#/food`) registra quello che mangi a partire da un testo scritto o dettato. Può essere un pasto solo ("80 g di pasta al pomodoro, una mela e 6 g di creatina") o più pasti insieme ("ieri sera pizza, oggi a colazione caffè e fette biscottate, a pranzo alle 13:30 riso e pollo"). Non ci sono selettori di data, ora o tipo di pasto: li deduce l'AI dal testo.

1. Una prima chiamata a Gemini divide il testo nei singoli pasti, ciascuno con tipo, giorno («ieri», «lunedì»...) ed eventuale ora. Senza ora vale l'orario tipico (08:00, 13:00, 16:30, 21:00). Se quel giorno c'è già un pasto dello stesso tipo, le voci si aggiungono a quello invece di crearne un altro. Se il testo non nomina nessun pasto, è un pasto solo, del tipo che corrisponde all'ora attuale.
2. Per ogni pasto, due alla volta, Gemini (`FOOD_LLM_MODEL`) divide il testo nei singoli alimenti e li cerca, uno alla volta:
   - prima nel **catalogo personale**, che sta nel SQLite locale;
   - poi nel **DB alimenti**: Open Food Facts + USDA FoodData Central, circa 3,15 milioni di alimenti, con ricerca vettoriale e full-text su nome e marca (vedi sotto **DB alimenti**).
   - **Fibre mancanti**: nel DB le fibre mancano spesso (in UE sono facoltative in etichetta) e risultano 0. Per le voci del DB con fibre a 0, una chiamata a Gemini senza ricerca stima il valore tipico per 100 g. Tocca solo le fibre, non il catalogo personale né gli integratori, e resta nel limite fisico (proteine + carboidrati + grassi + fibre ≤ 100 g). Alimenti senza fibre come carne, latticini e bevande restano a 0. La stima non compare nell'anteprima, solo nei log del container; se la chiamata fallisce le fibre restano a 0.
3. Sotto la casella compaiono i passi del motore: ricerche, risultati, errori degli shard. Gli stessi passi finiscono anche nei log del container (`docker compose logs -f`). L'analisi gira sul server, non nel browser: ricaricando la pagina o cambiando scheda continua, e tornando su Pasti riprende dal punto in cui è arrivata, anche da un altro dispositivo.
4. Controlli l'anteprima, divisa per pasto: puoi correggere tipo, giorno e ora di ogni pasto e le quantità, togliere voci o un pasto intero, poi premi **Salva**. Anche le correzioni dell'anteprima restano sul server finché non salvi o annulli. Il server ricalcola i valori dai dati per 100 g del DB.
   - **Quantità**: gli alimenti contati a pezzi restano in pezzi con i grammi stimati («1 pz (≈118 g)»); le misure di casa (cucchiai, tazze, fette) diventano grammi stimati («30 g (stimato)»).

Configurazione nel file `.env`: `GEMINI_API_KEY` e il DB alimenti. Senza uno dei due la sezione mostra lo storico, ma non analizza nuovi pasti. Con la chiave gratuita di Gemini (15 richieste al minuto) più pasti insieme possono superare il limite: il client riprova da solo dopo qualche secondo, quindi l'analisi è solo più lenta.

- **Gruppi alimentari**: ogni voce ha un gruppo (frutta, verdura, legumi, cereali integrali o raffinati, carne rossa, lavorata o bianca, pesce, dolci…), assegnato dall'IA durante l'analisi. Servono al punteggio e alle analisi. Le voci senza gruppo (lo storico) le classifica Gemini all'avvio del server, in blocchi (`FOOD_GROUPS_AUTO=false` per spegnerlo), o il pulsante in **Impostazioni**.
- **Obiettivi**: il tipo (dieta sana, il predefinito; dimagrire, mantenere, mettere su massa, con la variazione di peso voluta in % a settimana), calorie, proteine (in grammi o in g per kg di peso, calcolati sull'ultimo peso registrato), carboidrati, grassi e fibre. I valori non impostati sono quelli della dieta sana per un adulto medio (riferimenti UE: 2000 kcal, proteine 50 g, carboidrati 260 g, grassi 70 g, fibre 25 g). Se si impostano le calorie o alcuni macro, quelli non impostati si dividono le kcal che avanzano nella proporzione della dieta sana, così proteine, carboidrati e grassi sommano sempre alle calorie; le fibre si scalano sulle calorie. In Pasti e nella dashboard ci sono le barre di avanzamento di oggi; un avviso segnala i giorni di palestra con meno dell'80% delle proteine. L'assistente li legge e li può impostare (con conferma).
- **Modifica**: nello storico ogni pasto ha la matita ✏️ per cambiare data, ora, tipo e quantità, togliere voci o aggiungerne altre con una frase. Il pulsante **100 g** di ogni voce apre i valori per 100 g (kcal, proteine, carboidrati, grassi, fibre) da correggere, ad esempio fibre mancanti nel DB. La correzione vale solo per quella voce: non tocca il catalogo né gli altri pasti.
- **Token**: al primo inserimento la dashboard chiede `INGEST_TOKEN` e lo ricorda nel browser. Con `DASHBOARD_NO_TOKEN=true` nel file `.env`, dalla rete di casa la dashboard non lo chiede più; l'app HealthSync e l'import lo usano sempre. È una comodità per la LAN, non una protezione verso Internet: dietro Docker il server può vedere tutte le richieste come interne.
- **Voce**: dove la pagina è «sicura» (`localhost` o HTTPS) usa la dettatura del browser; se il browser non ce l'ha registra dentro la pagina e trascrive l'audio con Gemini. Dal telefono in HTTP (`http://<ip-pc>:8090`) il browser blocca il microfono, quindi si apre l'app di registrazione del telefono. Per avere il microfono anche lì con Chrome Android:
  1. sul telefono apri `chrome://flags/#unsafely-treat-insecure-origin-as-secure`;
  2. scrivi `http://<ip-pc>:8090` nel campo, metti il flag su **Enabled** e tocca **Relaunch**;
  3. ricarica la dashboard e consenti il microfono quando lo chiede.
- **I miei pasti** (scheda della pagina Pasti): pasti, alimenti e integratori che ripeti spesso, da registrare con un tocco, senza IA.
  - **Pasti salvati**: si creano da zero (cercando le voci nel catalogo e nel DB, o descrivendole con una frase) oppure dallo storico con ☆. **Registra** chiede pasto (colazione, pranzo, spuntino, cena), giorno, ora facoltativa e porzione.
  - **Alimenti** e **Integratori**: il catalogo personale, diviso in due. Valori per 100 g, unità e una **dose fissa** (o porzione abituale); nelle note le conversioni come «1 capsula ≈ 1 g». L'IA dei pasti li cerca prima del DB e, per gli integratori, usa sempre nome e unità del catalogo («2 pillole» di un integratore in capsule diventano «2 capsule») e la dose fissa se non ne dici un'altra.
  - Se quel giorno c'è già un pasto dello stesso tipo, le voci si aggiungono a quello; altrimenti si crea il pasto all'orario tipico.
  - Nel Registro, la card **Integratori di oggi** mostra quelli presi e, tratteggiati, quelli del catalogo ancora da prendere: un tocco li registra subito con la dose fissa.
  - L'assistente fa lo stesso con i tool `list_saved_meals`, `save_meal_template`, `update_saved_meal`, `delete_saved_meal`, `log_saved_meal` e `log_catalog_item`, sempre con conferma.
- **Analisi** (scheda della pagina Pasti): gli ultimi 7 o 30 giorni contro l'obiettivo e contro il periodo prima; l'andamento settimanale o mensile di calorie, proteine, carboidrati, grassi e fibre con la linea dell'obiettivo; le calorie per tipo di pasto; gli alimenti e i pasti più frequenti degli ultimi 90 giorni; il calendario degli integratori con la costanza. Le medie sono sui soli giorni registrati. L'assistente legge gli stessi dati con `nutrition_trends`, `top_foods` e `supplement_adherence`.
- **Punteggio dell'alimentazione** (in cima ad Analisi e come card della Dashboard): un voto da 0 a 100 per settimana, con almeno 4 giorni registrati. È metà **alimentazione sana** e metà **obiettivo**, e conta solo grammi per gruppo alimentare e valori nutrizionali, non come è scritto il pasto.
  - **Sana**: 10 componenti da 0 a 10, per 1000 kcal come nell'Healthy Eating Index 2020, più criteri dell'AHEI-2010 e del DQI-I: verdura, frutta, legumi e frutta secca, cereali integrali sul totale dei cereali, fibre, pesce, carne rossa e lavorata, dolci e bevande zuccherate, alcol, distribuzione dei macro.
  - **Obiettivo**, secondo dieta sana, dimagrire, mantenere o massa: calorie contro l'obiettivo (40, solo se le calorie le ha scelte l'utente), proteine in g per kg (30; 1,8-2,7 per dimagrire, 1,6-2,2 per la massa, 1,2-2,0 per mantenere, 0,8-1,6 per la dieta sana), andamento del peso degli ultimi 14 giorni contro la variazione voluta (20), costanza delle calorie (10). Le componenti senza dati (es. nessun peso) non contano e i loro punti vanno alle altre.
  - Il dettaglio mostra valore, obiettivo e punti di ogni componente; formule e fonti sono in `server/app/food/score.py`. L'assistente lo legge con `nutrition_score`.
- **Privacy**: i testi e gli audio dei pasti vengono inviati a Google (Gemini). Lo storico resta nel database locale.

### DB alimenti
Di default è un file SQLite separato, `foods.db` (circa 2 GB), che il server apre in sola lettura. Sta nel volume Docker `food-db` (`/food-db/foods.db` nel container), non in `data/`: su Docker Desktop (Windows, macOS) la cartella montata dal computer rende le ricerche anche dieci volte più lente, mentre un volume è veloce come su Linux. Non è un dato personale, quindi non va nei backup: se si cancella il volume, al primo avvio si riscarica. Con `FOOD_DB_PATH` si può mettere altrove. Contiene i prodotti di [Open Food Facts](https://world.openfoodfacts.org) (licenza [ODbL](https://opendatacommons.org/licenses/odbl/)) e gli alimenti generici di [USDA FoodData Central](https://fdc.nal.usda.gov) (pubblico dominio). La ricerca vettoriale usa il modello multilingue `paraphrase-multilingual-MiniLM-L12-v2` (via fastembed, già dentro l'immagine Docker). Prima c'è un confronto veloce su vettori binari, che il server carica in memoria all'avvio (circa 150 MB), poi il riordino col coseno sui migliori 200. La ricerca full-text usa FTS5, con gli accenti ignorati: prima i nomi identici alla ricerca, poi quelli con tutte le parole, poi quelli con alcune, infine le marche.

- **Primo avvio**: se `foods.db` manca e `FOOD_DB_URL` è impostato, il server lo scarica da solo (vedi **Dati scaricati al primo avvio**). Finché non è pronto, l'analisi IA dei pasti resta spenta e la pagina Pasti lo dice.
- **Generarlo da zero** con `scripts/food_db/build_food_db.py`, che ricostruisce il DB dalle sorgenti: `food.parquet` di Open Food Facts da [Hugging Face](https://huggingface.co/datasets/openfoodfacts/product-database) (circa 8 GB) e i JSON *Foundation Foods* e *SR Legacy* di FoodData Central. Gli id sono quelli delle sorgenti (barcode e fdcId), quindi i pasti già salvati restano collegati. Con una GPU NVIDIA (`--gpu`) ci vogliono circa 10 minuti, su CPU qualche ora. Lo script crea anche `foods.db.gz` e il suo `.sha256`, pronti da pubblicare:
  ```bash
  python -m venv .venv-fooddb && .venv-fooddb/bin/pip install -r scripts/food_db/requirements.txt
  .venv-fooddb/bin/python scripts/food_db/build_food_db.py --off food.parquet \
      --fdc-foundation FDC_foundation_foods.json --fdc-sr FDC_SR_legacy.json --out-dir release/
  ```
- **TiDB** (facoltativo): il vecchio catalogo su TiDB Cloud resta utilizzabile con `FOOD_DB=tidb` e `TIDB_HOST`, `TIDB_USER`, `TIDB_PASSWORD`. Senza `FOOD_DB` si usa il DB locale se `foods.db` esiste, altrimenti TiDB se è configurato.

## Assistente

L'**Assistente IA** è una chat con l'IA sui tuoi dati: corse, attività, pasti, integratori. Non ha una pagina sua: è il pulsante **✨ Assistente IA** in basso a destra, su ogni pagina. Aperto mostra la chat, il modello e lo storico delle chat, e resta aperto con la sua conversazione anche cambiando pagina. La card «Chiedi all'Assistente IA» della Dashboard lo apre con la domanda già inviata.

- **Domande**: il modello usa dei tool per leggere il database. Ci sono tool specifici (attività, riepiloghi di corsa, record, pasti, totali giornalieri, catalogo, ricerca alimenti) e un tool `query_sql` per le domande che non rientrano. Sotto ogni risposta si vedono i passi fatti e i token usati.
- **Modifiche**: pasti (registra, aggiungi voci, correggi quantità o valori per 100 g di una voce, elimina), catalogo personale, attività (aggiungi a mano, cambia tipo o titolo, elimina). Ogni modifica compare come card con l'anteprima: **non succede niente finché non premi Conferma**.
- **Pasti di tutta la giornata**: descrivi i pasti in un messaggio, indicando di quale si tratta (es. «a colazione yogurt e una banana, a pranzo 100 g di pasta al pomodoro, a cena salmone e insalata»). L'assistente crea un pasto per ciascuno, con il suo tipo, in un'unica card da confermare; se quel giorno c'è già un pasto dello stesso tipo, aggiunge le voci a quello. Senza orario usa 08:00, 13:00, 16:30 e 21:00; un giorno diverso da oggi va detto («ieri», «il 12»). In fondo alla card c'è il registro delle modifiche, con **Annulla modifica**.

### Sicurezza
- `query_sql` gira su una connessione SQLite aperta in sola lettura. Accetta solo una SELECT alla volta, con un filtro che blocca scritture, `ATTACH`, `PRAGMA` ed estensioni, un timeout di 3 s e al massimo 200 righe.
- I tool di scrittura toccano un record per chiamata (fanno eccezione i pasti di una giornata, al massimo 8 in una card), con al massimo 5 modifiche per messaggio, e validano i valori con gli stessi limiti delle API.
- Alla conferma il server esegue gli argomenti che ha salvato lui, cioè quelli mostrati nella card, non quelli che arrivano dal browser.
- Ogni modifica viene registrata nella tabella `agentaction` con lo stato precedente del dato, ed è da lì che si annulla.
- Le API `/api/agent/*` richiedono `INGEST_TOKEN`, perché anche una sola domanda consuma credito del provider.
- **Privacy**: le domande e i dati letti dai tool vengono inviati al provider del modello (Google per Gemini, Anthropic per Claude).

### Modelli
Senza configurazione ci sono Gemini (con `GEMINI_API_KEY` e il modello `AGENT_MODEL` del file `.env`), **Claude Opus 5.5** e **Claude Sonnet 5.5** (con `ANTHROPIC_API_KEY`, chiave da console.anthropic.com). Un modello senza chiave compare nel selettore come non disponibile. Per scegliere altri modelli crea `data/agent_models.json`:

```json
[
  {"id": "gemini", "label": "Gemini Flash Lite", "provider": "gemini", "model": "gemini-3.1-flash-lite",
   "api_key_env": "GEMINI_API_KEY"},
  {"id": "gemini-pro", "label": "Gemini Pro (sola lettura)", "provider": "gemini", "model": "<modello>",
   "api_key_env": "GEMINI_API_KEY", "allow_write": false},
  {"id": "claude", "label": "Claude Sonnet 5.5", "provider": "anthropic", "model": "claude-sonnet-5-5",
   "api_key_env": "ANTHROPIC_API_KEY", "options": {"max_tokens": 8000}}
]
```

- `api_key_env`: il **nome** della variabile del `.env` che contiene la chiave. La chiave non va mai nel JSON.
- `allow_write: false`: il modello non riceve i tool di scrittura.
- `tool_set: "simple"`: niente SQL, solo i tool specifici. Serve ai modelli piccoli.
- `options`: parametri del provider, per esempio `{"temperature": 0.2}`. Per Claude vanno nel corpo della richiesta: `max_tokens` (default 8192), `thinking` (`{"type": "adaptive"}` per farlo ragionare prima di rispondere), `timeout`.
- Claude: il provider `anthropic` usa la cache dei prompt (istruzioni, tool e conversazione), quindi i passaggi successivi della stessa risposta costano molto meno. Opus è il più capace, Sonnet costa meno ed è più veloce.

#### Modelli locali e altri provider
Il provider `openai_compat` parla con qualsiasi server compatibile con le API di OpenAI: Ollama, LM Studio, llama.cpp, vLLM, DeepSeek, OpenAI, OpenRouter. Cambiano solo `base_url` e la chiave, che per i server locali non serve.

```json
{"id": "qwen", "label": "Qwen3 1.7b (Ollama)", "provider": "openai_compat", "model": "qwen3:1.7b",
 "base_url": "http://host.docker.internal:11434/v1", "allow_write": false, "tool_set": "simple",
 "options": {"timeout": 300}}
```

- **Ollama**: `ollama pull qwen3:1.7b` (1,4 GB). Dal container l'host si raggiunge come `host.docker.internal`. Su Linux Ollama deve ascoltare su tutte le interfacce: imposta `OLLAMA_HOST=0.0.0.0` nel suo servizio.
- **Provider online** (DeepSeek, OpenAI, OpenRouter): metti il loro `base_url` (per esempio `https://api.deepseek.com/v1`) e `"api_key_env": "DEEPSEEK_API_KEY"`, con la chiave nel file `.env`.
- Ai modelli piccoli conviene dare `tool_set: "simple"` e `allow_write: false`: rispondono bene alle domande semplici, ma sbagliano facilmente SQL e modifiche.
- In `options` vanno i parametri della richiesta (`temperature`...) e `timeout` in secondi (default 120): su CPU la prima risposta può superare il minuto.

Per un provider con un'API diversa servono un modulo in `server/app/agent/providers/` con il metodo `complete()` e una riga in `PROVIDERS` in `server/app/agent/registry.py`.

### Report del coach
Ogni settimana l'assistente scrive un report della settimana conclusa (corsa, altri allenamenti, alimentazione, recupero, tre consigli), usando solo i tool di lettura. Lo trovi nella card **Report del coach** della Dashboard, con l'elenco dei report passati e il pulsante **Rigenera**.

Il server non è sempre acceso, quindi non c'è un orario fisso: il report viene scritto al primo avvio utile dopo lunedì alle 06:00, e poi il server ricontrolla ogni ora. `COACH_MODEL_ID` sceglie il modello; `COACH_AUTO=false` spegne la generazione automatica.

### Report dell'alimentazione
Allo stesso modo, ogni settimana l'assistente scrive il report dell'alimentazione: punteggio (sano e obiettivo) e confronto con la settimana prima, calorie e macro contro gli obiettivi, le componenti della dieta più deboli e più forti, gli integratori, tre consigli pratici. Lo legge dai tool `nutrition_score`, `nutrition_trends`, `top_foods`, `supplement_adherence` e `nutrition_goals`. Lo trovi in fondo a **Pasti → Analisi** e nella card **Report dell'alimentazione** della Dashboard. Il report del coach ora dedica all'alimentazione solo una o due frasi e rimanda a questo. Stesso modello (`COACH_MODEL_ID`); `NUTRITION_REPORT_AUTO=false` spegne la generazione automatica.

## Backup del database

Ogni giorno a mezzanotte il server copia il database in `data/backups/` con la backup API di SQLite, quindi la copia è consistente anche mentre il server scrive. Se a mezzanotte il PC era spento o in standby, il backup parte appena il server torna attivo (il controllo è ogni minuto). Un **Backup adesso** fatto in giornata vale come backup del giorno; quello «prima del ripristino» no. I giorni in cui il server è rimasto spento non hanno backup, ma in quei giorni il database non cambia. Si tengono un backup al giorno per gli ultimi 7 giorni (anche quelli fatti con **Backup adesso**), una copia a settimana per 4 settimane e una sola copia «prima del ripristino», con lo stato prima dell'ultimo ripristino. Nella pagina **Impostazioni** (l'ingranaggio ⚙ in alto a destra) ci sono l'elenco, **Backup adesso** e **Ripristina**. Il ripristino chiede conferma scrivendo `RIPRISTINA`, e prima di ripristinare il server fa un backup dello stato attuale, così si può tornare indietro.

I backup vanno sull'**HDD esterno** (ext4, montato su `/mnt/backup_hdd` come in `homelab/backup_manager.sh`): `docker-compose.yml` monta `/mnt/backup_hdd/health-tracker` nel container. Va preparato una volta:

```bash
sudo mkdir -p /mnt/backup_hdd/health-tracker
sudo touch /mnt/backup_hdd/health-tracker/HEALTH_BACKUPS
```

Il file `HEALTH_BACKUPS` serve a riconoscere l'HDD: se manca (HDD non montato), i backup ripiegano su `data/backups/` e la pagina Impostazioni mostra un avviso, invece di riempire di nascosto l'SSD. Per un altro percorso imposta `BACKUP_HOST_DIR` nel file `.env`.

## Server MCP

Il server espone su `http://<ip-pc>:8090/mcp` un server [MCP](https://modelcontextprotocol.io) **in sola lettura**: gli stessi tool di lettura dell'assistente (attività, riepiloghi, record, pasti, catalogo, `query_sql`...), utilizzabili da client esterni come Claude Code, Claude Desktop o LM Studio. Di default non c'è nessun tool di scrittura.

**Proposte di modifica** (facoltative): con `MCP_PROPOSALS=true` nel `.env` l'MCP espone anche i tool di scrittura dell'assistente (registrare un pasto, un pasto salvato o un integratore, modificare il catalogo…), ma **chiamarli non modifica niente**: crea una proposta in attesa, con la stessa anteprima della chat. Le proposte si decidono solo nella dashboard, che ha la sua autenticazione: al caricamento della pagina compare un popup con un tab per proposta e i pulsanti **Approva** / **Rifiuta**; dopo ogni decisione si passa al tab successivo, e chiudendo il popup le proposte rimaste ricompaiono al prossimo caricamento. Nessun tool MCP può approvare. Le modifiche approvate finiscono nel registro dell'assistente, con **Annulla modifica**. Al massimo `MCP_PROPOSALS_MAX` (default 20) proposte in attesa: nel caso peggiore chi ha il token MCP crea proposte da scartare, ma non tocca i dati. Il flag è spento di default, così un MCP esposto per sbaglio resta in sola lettura.

1. Scegli un token e mettilo nel file `.env` come `MCP_TOKEN` (diverso da `INGEST_TOKEN`), poi riavvia il container. Senza `MCP_TOKEN` il server MCP è spento.
2. Registralo nel client:
   - **Claude Code**: `claude mcp add --transport http health http://<ip-pc>:8090/mcp --header "Authorization: Bearer <MCP_TOKEN>"`
   - **Claude Desktop** e **LM Studio** (`mcp.json`), dove il client accetta server HTTP con header:
     ```json
     {"mcpServers": {"health": {"url": "http://<ip-pc>:8090/mcp", "headers": {"Authorization": "Bearer <MCP_TOKEN>"}}}}
     ```
     Se il client accetta solo server locali, usa il ponte `npx mcp-remote http://<ip-pc>:8090/mcp --header "Authorization: Bearer <MCP_TOKEN>"` come comando.
3. Prova: `npx @modelcontextprotocol/inspector --cli http://<ip-pc>:8090/mcp --transport http --method tools/list --header "Authorization: Bearer <MCP_TOKEN>"`.

Chi parla MCP è il client, non il modello: un modello locale (Ollama) lo usa attraverso un client che supporta MCP, come LM Studio o Open WebUI. Per l'accesso da Internet servono HTTPS e, per i connettori web, OAuth: qui non sono configurati, il server è pensato per la LAN.

## API

| Metodo | Percorso | Note |
|---|---|---|
| POST | `/api/ingest/runs` | Batch di corse (token richiesto) |
| GET | `/api/ingest/last-sync` | Fine dell'ultima corsa ricevuta (token) |
| POST | `/api/import/samsung-export` | Upload dello ZIP (token) |
| GET, PUT | `/api/modules` | Moduli accesi (`{"enabled": ["runs", "food", ...]}`); PUT con token |
| GET | `/api/runs`, `/api/runs/{id}` | Lista corse (solo corsa e tapis roulant) e dettaglio di qualsiasi attività (FC, velocità, GPS, splits, best effort) |
| GET | `/api/activities?start=&end=&type=` | Tutte le attività, di ogni tipo |
| GET | `/api/activities/types` | Tipi di attività presenti nei dati, con il conteggio |
| GET | `/api/stats/summary?period=week\|month\|year` | Totali per periodo |
| GET | `/api/stats/records`, `/api/stats/trend` | Record personali e andamento |
| POST | `/api/food/analyze` | Analisi AI di un pasto, stream NDJSON di passi e risultato (token) |
| POST | `/api/food/transcribe` | Trascrizione di un audio (token) |
| GET/POST | `/api/meals` | Storico pasti / salvataggio di un pasto confermato (token per POST) |
| GET | `/api/meals/daily?days=30` | Totali giornalieri e integratori |
| GET/POST/DELETE | `/api/food/catalog` | Catalogo personale (token per POST/DELETE) |
| GET/PATCH/DELETE | `/api/meals/{id}` | Dettaglio, modifica (data/tipo), eliminazione di un pasto (token per PATCH/DELETE) |
| POST | `/api/meals/{id}/items` | Aggiunge voci a un pasto (token) |
| PATCH/DELETE | `/api/meal-items/{id}` | Corregge la quantità o elimina una voce (token) |
| POST | `/api/activities` | Attività inserita a mano (token) |
| PATCH/DELETE | `/api/activities/{id}` | Cambia tipo o titolo, oppure elimina un'attività (token) |
| GET | `/api/agent/models` | Modelli dell'assistente disponibili (token) |
| POST | `/api/agent/chat`, `/api/agent/confirm` | Chat e conferma delle modifiche, stream NDJSON (token) |
| GET/DELETE | `/api/agent/conversations[/{id}]` | Conversazioni salvate (token) |
| GET/POST | `/api/agent/actions`, `/api/agent/actions/{id}/undo` | Registro delle modifiche e annullamento (token) |
| GET | `/api/sleep`, `/api/sleep/summary`, `/api/sleep/{id}` | Sonni, riepilogo per notte con le medie, dettaglio con le fasi |
| POST, DELETE | `/api/sleep`, `/api/sleep/{id}` | Sonno inserito a mano (orari locali, minuti svegli); si cancellano solo quelli manuali |
| GET | `/api/metrics`, `/api/metrics/{metrica}?start=&end=&aggregate=&fn=` | Metriche disponibili e serie di una metrica |
| GET | `/api/raw`, `/api/raw/{dataset}` | Dataset grezzi di Samsung Health e loro righe |
| POST | `/api/ingest/sleep`, `/api/ingest/metrics` | Sonno e metriche dall'app (token) |
| GET | `/api/ingest/last-sync-data` | Ultimi sonni e metriche ricevuti da una fonte (token) |
| GET | `/api/gym/exercises?q=&muscle=`, `/api/gym/exercises/{id}` | Libreria esercizi, dettaglio con lo storico personale |
| GET | `/api/gym/exercises/{id}/image/{n}` | Immagine dell'esercizio (cache locale) |
| GET/POST/PUT/DELETE | `/api/gym/templates[/{id}]` | Workout (blueprint); scritture bloccate durante un allenamento (409) |
| POST | `/api/gym/sessions` | Avvia un allenamento da un workout o libero |
| GET/PUT/DELETE | `/api/gym/sessions[/{uuid}]`, `/api/gym/sessions/active` | Sessioni; il PUT salva la sessione intera (idempotente) |
| POST | `/api/gym/sessions/{uuid}/to-template` | Aggiorna un workout o ne crea uno dalla sessione |
| GET | `/api/gym/progress` | Volume, muscoli, record |
| GET/POST/DELETE | `/api/gym/measurements` | Misure corporee |
| GET/POST/DELETE | `/api/gym/media`, `/api/gym/media/{id}/file` | Foto e video di progresso (sempre con token) |
| GET | `/api/load?days=` | Carico, rapporto acuto/cronico, prontezza e avvisi |
| GET/PUT | `/api/food/goals` | Obiettivi nutrizionali e avanzamento (token per PUT) |
| GET/POST | `/api/backups`, `/api/backups/{nome}/restore` | Backup del database (token) |
| GET/PUT/DELETE | `/api/dashboard` | Layout della dashboard (token per PUT/DELETE) |
| GET | `/api/coach/reports`, `/api/coach/reports/latest` | Report settimanali del coach |
| POST | `/api/coach/reports/generate?week_start=` | Genera o rigenera un report (token) |
| POST | `/mcp` | Server MCP in sola lettura, con proposte di modifica se `MCP_PROPOSALS=true` (token `MCP_TOKEN`) |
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
