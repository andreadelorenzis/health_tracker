# Report della notte del 13/11/2026

Branch: `night/2026-11-13` (nessun push). Il DB reale e il container non sono stati toccati: le prove girano su una copia del DB.

## Stato

| # | Punto | Stato |
|---|---|---|
| 1 | Fix piccoli e modifica dei pasti nella UI | fatto |
| 2 | Adapter OpenAI-compatibile + Ollama | fatto |
| 3 | Server MCP in sola lettura | fatto |
| 4 | Report settimanale del coach | fatto |
| 5 | Import completo, Sonno, Altri dati | non iniziato |
| 6 | Dashboard personalizzabile | non iniziato |
| 7 | Workout tracker | non iniziato |
| 8 | HealthSync: sonno e altri dati | non iniziato |
| 9 | App Android Palestra | non iniziato |
| 10 | App Wear OS | non iniziato |

## Variabili nuove per il `.env`
Tutte facoltative; sono descritte in `.env.example`.

| Variabile | Default | A cosa serve |
|---|---|---|
| `MIN_ACTIVITY_S` | `60` | Le attività più corte restano nel DB ma non compaiono in liste e statistiche |
| `DASHBOARD_NO_TOKEN` | `false` | `true`: dalla rete di casa la dashboard non chiede il token |
| `MCP_TOKEN` | vuoto | Token del server MCP; vuoto = MCP spento |
| `COACH_MODEL_ID` | vuoto | Modello del report del coach (vuoto = il primo disponibile) |
| `COACH_AUTO` | `true` | `false`: niente report automatico il lunedì |

## 1. Fix piccoli e modifica dei pasti
- **Tab**: ordine Attività · Corse · Pasti · Assistente. La pagina Corse è su `#/runs`; `#/` apre Attività (diventerà la Dashboard al punto 6). Sul telefono il menu scorre in orizzontale.
- **Sessioni brevi**: nascoste sotto i 60 s in liste, statistiche, record, calendario e tool dell'assistente. Nella pagina Attività c'è la casella "brevi" per rivederle. Le API di lista accettano `include_short=true`.
- **`DASHBOARD_NO_TOKEN`**: vale solo per richieste da loopback o da reti private. Sincronizzazione (`/api/ingest/*`) e import chiedono sempre il token.
  - Limite: dietro Docker Desktop tutte le richieste possono arrivare con l'IP interno di Docker, quindi sembrano "di casa". Va bene sulla LAN; non è una protezione verso Internet.
- **Modifica dei pasti**: nello storico della pagina Pasti ogni pasto ha la matita ✏️. Si cambiano data, ora e tipo, le quantità, si tolgono voci e se ne aggiungono con una frase ("30 g di parmigiano"). Niente viene salvato finché non premi Salva.
- **Frontend**: il router ora è una tabella di sezioni (`registerView`) e l'avvio è in `server/web/main.js`; le sezioni nuove avranno un file ciascuna.
- Come provarlo: pagina Attività (casella "brevi"), pagina Pasti (matita su un pasto).
- **Da verificare a mano**: l'editor dei pasti e il menu su telefono li ho controllati solo con i test delle API e il controllo di sintassi del JS, non in un browser.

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

## Scelte fatte al posto tuo
- Un solo commit per il punto 1 invece dei due previsti: le modifiche toccano le stesse righe di `app.js`.
- Punti 3 e 4 in un solo commit, per lo stesso motivo (`main.py`, `config.py`).

## Prove end-to-end
(aggiornato a fine notte)

## Spazio disco
- Modello Ollama `qwen3:1.7b`: 1,4 GB.
