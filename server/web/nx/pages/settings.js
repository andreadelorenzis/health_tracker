// Settings: appearance, modules, profile, assistant, access, backups, food groups, data.
import { html, useState, useEffect, ls, cap, n0, n1, F, useApi, getJson, authFetch, authJson, send, invalidate, notify, fail, ask, getToken, setToken, appConfig,
  MODULES, enabled, setModules, aiModel, theme, hrMaxPref, zoneModePref, zoneScale, PageHead, Panel, Seg, Dialog, IconBtn, Kv } from "../lib.js";

const MOD_INFO = { runs: ["Corse", "var(--a-runs)"], food: ["Pasti", "var(--a-food)"], sleep: ["Sonno", "var(--a-sleep)"], gym: ["Palestra", "var(--a-gym)"], activities: ["Attività", "var(--a-act)"] };
const Toggle = ({ on, onChange, label }) => html`<button type="button" class="switch ${on ? "on" : ""}" role="switch" aria-checked=${on} aria-label=${label} onClick=${() => onChange(!on)}><span></span></button>`;
const Row = ({ title, hint, children }) => html`<div class="set-row"><span>${title}${hint && html`<small>${hint}</small>`}</span>${children}</div>`;

function Look() {
  return html`<${Panel} title="Aspetto"><div class="pad set-rows">
    <${Row} title="Tema" hint="«Sistema» segue l'impostazione del dispositivo."><${Seg} value=${theme.value} onChange=${(v) => (theme.value = v)} label="Tema" options=${[["system", "Sistema"], ["light", "Chiaro"], ["dark", "Scuro"]]} /><//>
  </div><//>`;
}
function Modules() {
  const on = enabled.value;
  const set = async (k, v) => {
    try { await setModules(v ? MODULES.filter((x) => x === k || on.includes(x)) : on.filter((x) => x !== k)); notify(`${MOD_INFO[k][0]} ${v ? "attivata" : "disattivata"}`); }
    catch (e) { fail("Moduli non salvati", e); }
  };
  return html`<${Panel} title="Moduli"><div class="pad set-rows">
    ${MODULES.map((k) => html`<${Row} title=${html`<span><i class="dot" style="background:${MOD_INFO[k][1]}"></i> ${MOD_INFO[k][0]}</span>`}><${Toggle} on=${on.includes(k)} label=${MOD_INFO[k][0]} onChange=${(v) => set(k, v)} /><//>`)}
    <p class="note">Un modulo spento sparisce dal menu e dalla dashboard su tutti i dispositivi, e i suoi strumenti non sono più disponibili per l'assistente, il coach e l'MCP. I dati restano, l'importazione continua e la pagina si apre ancora dal suo indirizzo. Si possono cambiare anche dall'assistente.</p>
  </div><//>`;
}
function Profile() {
  const [cfg, setCfg] = useState(null), g = useApi("/api/food/goals?days=1");
  useEffect(() => { appConfig().then(setCfg); }, []);
  const zs = zoneScale(cfg);
  return html`<${Panel} title="Profilo"><div class="pad set-rows">
    <${Row} title="FC massima" hint="Per zone cardiache e bande dei grafici, su questo dispositivo. Vuoto = valore del server (${cfg?.hr_max ?? "–"}). Z2 = ${n0(zs.bpm(0.6))}–${n0(zs.bpm(0.7))} bpm.">
      <span class="qty"><input class="field numin" type="number" min="120" max="230" placeholder=${cfg?.hr_max ?? ""} value=${hrMaxPref.value || ""} onChange=${(e) => { hrMaxPref.value = Number(e.target.value) || 0; notify("FC massima aggiornata"); }} /> <span class="u">bpm</span></span><//>
    <${Row} title="Zone cardiache" hint=${`% della FC massima, oppure Karvonen: % della riserva cardiaca (FC max − FC a riposo). FC a riposo: ${cfg?.hr_rest ? `${cfg.hr_rest} bpm (mediana degli ultimi 14 giorni, calcolata dalla FC dell'orologio)` : "non ancora disponibile, servono almeno 3 giorni di dati"}.`}>
      <${Seg} value=${zoneModePref.value} options=${[["max", "% FC max"], ["karvonen", "Karvonen"]]} label="Zone cardiache" onChange=${(v) => { zoneModePref.value = v; }} /><//>
    <${Row} title="Peso" hint="Dall'ultima pesata, per le proteine in g/kg."><b class="mono">${g.data?.weight_kg ? `${n1(g.data.weight_kg)} kg` : "–"}</b><//>
    <${Row} title="Obiettivi nutrizionali" hint="Calorie, proteine, carboidrati, grassi e fibre."><a class="btn sm" href="#/food">Apri nei Pasti</a><//>
  </div><//>`;
}
// dropdown menu with label and description (scrollable); items with group "special" go under a divider and «Speciali»
function Picker({ value, options, onChange, label }) {
  const item = (o) => html`<li role="option" aria-selected=${o.id === value} class=${o.id === value ? "on" : ""} onClick=${() => { setOpen(false); if (o.id !== value) onChange(o.id); }}><b>${o.label}</b><small>${o.hint}</small></li>`;
  const main = options.filter((o) => o.group !== "special"), special = options.filter((o) => o.group === "special");
  const [open, setOpen] = useState(false), [right, setRight] = useState(false), cur = options.find((o) => o.id === value) || options[0];
  useEffect(() => { if (!open) return; const close = (e) => { if (!e.target.closest?.(".picker")) setOpen(false); }; document.addEventListener("pointerdown", close); return () => document.removeEventListener("pointerdown", close); }, [open]);
  return html`<div class="picker"><button type="button" class="field picker-btn" aria-haspopup="listbox" aria-expanded=${open} aria-label=${label} onClick=${(e) => { const r = e.currentTarget.getBoundingClientRect(), box = e.currentTarget.closest(".panel")?.getBoundingClientRect(); setRight(r.left + 288 > Math.min(innerWidth, box?.right ?? innerWidth)); setOpen(!open); }}>${cur.label} <span class="muted">▾</span></button>
    ${open && html`<ul class="picker-list ${right ? "right" : ""}" role="listbox" aria-label=${label}>${main.map(item)}${special.length > 0 && html`${main.length > 0 && html`<li class="picker-sep" role="separator"></li>`}<li class="picker-head" role="presentation">Speciali</li>${special.map(item)}`}</ul>`}</div>`;
}
const modelOpt = (m) => html`<option value=${m.id} disabled=${!m.available}>${m.label || m.id}${m.available ? "" : ` — ${m.problem}`}${m.allow_write ? "" : " (sola lettura)"}</option>`;
function Assistant() {
  const [ai, setAi] = useState(null), [pers, setPers] = useState(null);
  const loadAi = () => authJson("/api/ai-models").then(setAi);
  useEffect(() => { if (getToken()) loadAi().catch(() => {}); getJson("/api/personality").then(setPers).catch(() => {}); }, []);
  const savePers = async (v) => { try { const out = await send("PUT", "/api/personality", { personality: v }, { refresh: false }); setPers(out); notify(`Personalità: ${out.personalities.find((x) => x.id === v)?.label}`); } catch (e) { fail("Personalità non salvata", e); } };
  const saveAi = async (k, v) => { try { const out = await send("PUT", "/api/ai-models", { [k]: v }, { refresh: false }); setAi(out); if (k === "model") aiModel.value = v; notify("Modello aggiornato"); } catch (e) { fail("Modello non salvato", e); } };
  const load = html`<button class="btn sm" onClick=${() => loadAi().catch((e) => fail("Modelli non caricati", e))}>Carica i modelli</button>`;
  return html`<${Panel} title="Assistente IA"><div class="pad set-rows">
    <${Row} title="Modello" hint="Per tutto: assistente, analisi dei pasti, report settimanali, gruppi alimentari e fibre. Vale su tutti i dispositivi; si cambia anche dal pannello dell'assistente.">
      ${ai ? html`<select class="field" value=${ai.model} onChange=${(e) => saveAi("model", e.target.value)}>${ai.models.map(modelOpt)}</select>` : load}<//>
    <${Row} title="Modello per le foto dei pasti" hint="Descrive la foto in testo (alimenti e grammi stimati); poi l'analisi prosegue con il modello sopra. Solo modelli che leggono le immagini: Gemini o Claude con abbonamento.">
      ${ai ? html`<select class="field" value=${ai.photo_model} onChange=${(e) => saveAi("photo_model", e.target.value)}>${ai.photo_models.map(modelOpt)}</select>` : load}<//>
    <${Row} title="Personalità dell'IA" hint="Il tono dell'assistente e dei report settimanali. «Standard» lascia tutto com'è; le altre cambiano solo lo stile, i dati restano gli stessi. Vale dal prossimo messaggio o report (o con Rigenera).">
      ${pers ? html`<${Picker} value=${pers.personality} options=${pers.personalities} onChange=${savePers} label="Personalità dell'IA" />` : html`<span class="muted small">–</span>`}<//>
    <${Row} title="Proposte di modifica dall'MCP" hint="Le modifiche chieste da Claude Desktop o da altri client MCP arrivano come proposte da approvare nel pannello dell'assistente. Si attivano con MCP_PROPOSALS nel file .env."><span class="muted small">dal server</span><//>
  </div><//>`;
}
function Access() {
  const [dlg, setDlg] = useState(false), [tok, setTok] = useState(""), t = getToken();
  return html`<${Panel} title="Accesso"><div class="pad set-rows">
    <${Row} title="Token del server" hint="Serve per modificare i dati da questo browser. Resta salvato solo qui.">
      <span style="display:flex;gap:8px;align-items:center"><span class="mono muted">${t ? `••••••••${t.slice(-4)}` : "non impostato"}</span><button class="btn sm" onClick=${() => setDlg(true)}>${t ? "Cambia" : "Imposta"}</button>
        ${t && html`<button class="btn sm" onClick=${() => { setToken(""); notify("Token dimenticato su questo browser"); setTok(" "); setTok(""); }}>Dimentica</button>`}</span><//>
  </div>
  ${dlg && html`<${Dialog} title="Token del server" onClose=${() => setDlg(false)} onSubmit=${() => { setToken(tok.trim()); setDlg(false); setTok(""); notify("Token salvato in questo browser"); }}>
    <label>Token <input class="field" type="password" value=${tok} onInput=${(e) => setTok(e.target.value)} required autocomplete="off" autoFocus /></label>
    <p class="note">È il valore di <code>INGEST_TOKEN</code> nel file <code>.env</code> del server.</p>
    <div class="actions"><button type="button" class="btn" onClick=${() => setDlg(false)}>Annulla</button><button class="btn primary">Salva</button></div><//>`}<//>`;
}

const RESTORE_WORD = "RIPRISTINA";
function Backups() {
  const r = useApi("/api/backups", { auth: true });
  const [busy, setBusy] = useState(false), [restore, setRestore] = useState(null), [word, setWord] = useState(""), [fresh, setFresh] = useState(null), [working, setWorking] = useState(false);
  const fmt = (iso) => `${F.shortY.format(new Date(iso))} ${F.time.format(new Date(iso))}`;
  const when = (b) => (b.created ? fmt(b.created) : b.name);
  const label = (b) => b.name.replace(/^health-\d{8}-\d{6}-?|\.db$/g, "").replace(/-/g, " ");
  const now = async () => { setBusy(true); try { const made = await send("POST", "/api/backups", undefined); setFresh(made.name); notify(`Backup creato (${(made.size / 1048576).toFixed(1)} MB)`); } catch (e) { fail("Backup non riuscito", e); } finally { setBusy(false); } };
  const doRestore = async () => {
    const b = restore; setRestore(null); setWord(""); setWorking(true);
    try { const out = await send("POST", `/api/backups/${encodeURIComponent(b.name)}/restore`, undefined); setFresh(out.safety_backup); setWorking(false);
      await ask({ title: "Backup ripristinato", cancel: false, text: `I dati sono tornati com'erano il ${when(b)}. Lo stato di prima è salvato nel backup evidenziato («prima del ripristino»): se hai sbagliato, ripristina quello.` });
    } catch (e) { setWorking(false); fail("Ripristino non riuscito, i dati non sono stati toccati", e); }
  };
  return html`<${Panel} title="Backup del database" right=${html`<button class="btn sm" style="margin-left:auto" disabled=${busy || !r.data} onClick=${now}>${busy ? "Backup in corso…" : "Backup adesso"}</button>`}>
    ${r.error ? html`<div class="empty">${r.error.message}</div>` : !r.data ? html`<div class="empty">Caricamento…</div>` : html`
      <p class="note" style="padding:10px 12px 0">Ogni giorno a mezzanotte, o appena il server si riaccende, una copia in <code>${r.data.dir}</code>: uno al giorno per 7 giorni, uno a settimana per 4 settimane e l'ultimo «prima del ripristino».</p>
      ${r.data.warning && html`<p class="note" style="padding:6px 12px 0;color:var(--warn)">⚠ ${r.data.warning}</p>`}
      ${r.data.backups.length ? html`<table><tbody>${r.data.backups.map((b) => html`<tr class="hov ${b.name === fresh ? "sel" : ""}"><td class="mono">${when(b)}</td>
        <td class="muted small">${label(b)}${b.restore && html`<br />ripristino del ${fmt(b.restore.restored_at)}`}</td><td class="n mono">${(b.size / 1048576).toFixed(1)} MB</td>
        <td class="acts"><${IconBtn} icon="restore" tip="Ripristina" onClick=${() => setRestore(b)} /></td></tr>`)}</tbody></table>` : html`<div class="empty">Ancora nessun backup.</div>`}`}
    ${working && html`<div class="scrim"><div class="dialog"><b>Ripristino in corso… non chiudere la pagina</b></div></div>`}
    ${restore && html`<${Dialog} title="Ripristinare questo backup?" onClose=${() => { setRestore(null); setWord(""); }} onSubmit=${() => word === RESTORE_WORD && doRestore()}>
      <p class="note" style="font-size:.88rem">Tutti i dati tornano com'erano il <b>${when(restore)}</b>: quello registrato dopo sparisce dalla dashboard. Prima del ripristino il server salva una copia dello stato attuale, per poter tornare indietro.</p>
      <label>Per confermare scrivi <code>${RESTORE_WORD}</code><input class="field" value=${word} onInput=${(e) => setWord(e.target.value.trim())} autocomplete="off" autoFocus /></label>
      <p class="note">${word === RESTORE_WORD ? "✓ Pulsante sbloccato" : word && !RESTORE_WORD.startsWith(word.toUpperCase()) ? "Il testo non corrisponde" : word && word !== word.toUpperCase() ? "Scrivilo in maiuscolo" : ""}</p>
      <div class="actions"><button type="button" class="btn" onClick=${() => { setRestore(null); setWord(""); }}>Annulla</button><button class="btn danger" disabled=${word !== RESTORE_WORD}>Ripristina</button></div><//>`}<//>`;
}
function Groups() {
  const r = useApi("/api/food/groups");
  const st = r.data?.status;
  useEffect(() => { if (st?.running) { const t = setTimeout(invalidate, 3000); return () => clearTimeout(t); } }, [st?.running, st?.done]);
  const run = async () => { try { const out = await send("POST", "/api/food/groups/backfill"); notify(out.started ? "Classificazione avviata" : "Già in corso"); } catch (e) { fail("Non avviata", e); } };
  return html`<${Panel} title="Gruppi alimentari" right=${html`<button class="btn sm" style="margin-left:auto" disabled=${!r.data || st?.running} onClick=${run}>${st?.running ? `In corso… ${st.done}/${st.todo}` : "Classifica adesso"}</button>`}>
    <div class="pad"><p class="note">Ogni alimento dei pasti ha un gruppo (frutta, verdura, cereali integrali, carne rossa…) per il punteggio e le analisi. L'IA lo assegna analizzando il pasto; quelli senza gruppo si classificano all'avvio del server o da qui.</p>
      ${r.data && html`<p style="margin:8px 0 0">${r.data.missing ? html`<b>${r.data.missing}</b> alimenti senza gruppo.` : "✓ Tutti gli alimenti hanno un gruppo."}${st?.error && html` <span style="color:var(--danger)">Ultimo tentativo non riuscito: ${st.error}</span>`}</p>`}</div><//>`;
}
// resources downloaded on first start (food DB, exercise images): status only, no automatic warning
const DL_TEXT = { ready: "pronto", not_configured: "download non configurato", idle: "in attesa del riavvio", waiting: "in coda", verifying: "verifica del checksum…", installing: "installazione…" };
const mb = (b) => `${(b / 1048576).toFixed(0)} MB`;
function dlText(d) {
  if (d.status === "downloading") return d.total ? `download ${Math.floor((100 * d.done) / d.total)}% (${mb(d.done)} di ${mb(d.total)})` : `download ${mb(d.done || 0)}`;
  if (d.status === "error") return `non riuscito: ${d.error}. Si riprova al prossimo riavvio.`;
  return DL_TEXT[d.status] || d.status;
}
function Downloads() {
  const r = useApi("/api/config");
  const list = r.data?.downloads || [];
  const busy = list.some((d) => !["ready", "not_configured", "error", "idle"].includes(d.status));
  useEffect(() => { if (busy) { const t = setTimeout(invalidate, 2000); return () => clearTimeout(t); } }, [busy, r.data]);
  return html`<${Panel} title="Dati scaricati"><div class="pad set-rows">
    ${list.map((d) => html`<${Row} title=${d.label} hint=${d.name === "foods_db" ? "Ricerca alimenti" : "In data/exercises/"}><span class="muted small">${dlText(d)}</span><//>`)}
    <p class="note">Si scaricano da soli al primo avvio del server, se mancano (indirizzi in <code>FOOD_DB_URL</code> ed <code>EXERCISE_IMAGES_URL</code> nel file <code>.env</code>).</p>
  </div><//>`;
}
const DataLinks = () => html`<${Panel} title="Dati"><div class="pad set-rows">
  <${Row} title="Altri dati" hint="Metriche di Samsung Health oltre ad allenamenti e sonno: cuore, passi, peso, composizione corporea…"><a class="btn sm" href="#/data">Apri</a><//>
  <${Row} title="Dati grezzi" hint="I dataset originali con tutte le colonne."><a class="btn sm" href="#/data/raw">Apri</a><//></div><//>`;

export function Settings() {
  return html`<${PageHead} title="Impostazioni" />
    <div class="grid2"><div class="stack"><${Look} /><${Modules} /><${Profile} /><${DataLinks} /><${Downloads} /></div><div class="stack"><${Assistant} /><${Access} /><${Backups} /><${Groups} /></div></div>`;
}
