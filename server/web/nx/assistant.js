// AI assistant: side panel available in every new page. Streaming chat with steps and actions to confirm,
// edit proposals from the MCP, change log. After a confirmation or an undo the pages refresh by themselves.
import { html, signal, computed, batch, useState, useEffect, useRef, ls, F, authFetch, authJson, readNdjson, invalidate, notify, fail, send, aiModel, ask, getToken, appConfig, Icon, IconBtn } from "./lib.js";
import { Steps } from "./pages/food_common.js";
import { Md } from "./report.js";

const open = signal(false), tab = signal("chat"), busy = signal(false);
const items = signal([]);                       // chat turns
const convId = signal(ls.get("nxAgentConv", "") || "");
const convs = signal([]), models = signal(null), model = aiModel;
const proposals = signal([]), log = signal(null);
const decided = signal({});                     // proposal id → outcome, until the list reloads
const waiting = computed(() => proposals.value.filter((p) => !decided.value[p.id]).length);
const STATUS = { pending: "in attesa", approved: "fatto", rejected: "rifiutato", failed: "non riuscito", undone: "annullato" };
const EXAMPLES = ["Quanti km ho corso questo mese rispetto al mese scorso?", "Come sta andando il mio passo medio nelle ultime 8 settimane?", "Quante proteine ho mangiato in media negli ultimi 7 giorni?", "Aggiungi 6 g di creatina a colazione di oggi"];
let ready = false;

const setConv = (id) => { convId.value = id ? String(id) : ""; ls.set("nxAgentConv", convId.value || null); };
async function loadConvs() { try { convs.value = (await authJson("/api/agent/conversations")).conversations; } catch (_) {} }
async function loadLog() { try { log.value = (await authJson("/api/agent/actions?limit=30")).actions.filter((a) => a.status !== "pending"); } catch (e) { log.value = []; } }
export async function loadProposals() {
  const c = await appConfig();
  if (c.token_required !== false && !getToken()) return;           // do not ask for the token just to open the page
  try { const list = (await authJson("/api/agent/proposals")).proposals; batch(() => { proposals.value = list; decided.value = {}; }); } catch (_) {}
}
async function openConv(id) {
  setConv(id);
  if (!id) { items.value = []; return; }
  try {
    const c = await authJson(`/api/agent/conversations/${id}`);
    const out = [];
    for (const m of c.messages) {
      if (m.role === "user") out.push({ role: "user", text: m.text });
      else if (m.text || m.tools.length) out.push({ role: "assistant", texts: m.text ? [m.text] : [], tools: m.tools.map((t) => t.name), steps: [], actions: [], done: true });
    }
    const pend = c.actions.filter((a) => a.status === "pending");
    if (pend.length) out.push({ role: "assistant", texts: [], tools: [], steps: [], actions: pend, done: true });
    items.value = out;
  } catch (_) { setConv(""); items.value = []; }
}
// changing the model here changes it in Settings: one model for the whole app
async function setModel(id) {
  const prev = model.value;
  model.value = id;
  try { await send("PUT", "/api/ai-models", { model: id }, { refresh: false }); notify("Modello aggiornato per tutta l'app"); }
  catch (e) { model.value = prev; fail("Modello non salvato", e); }
}
async function init() {
  if (ready) return;
  ready = true;
  try {
    models.value = await authJson("/api/agent/models");
    model.value = models.value.default || "";      // the model chosen in Settings
  } catch (e) { ready = false; fail("Assistente non disponibile", e); return; }
  await Promise.all([openConv(convId.value), loadConvs(), loadLog(), loadProposals()]);
}

// replaces an action (same id) wherever it appears in the chat
const replaceAction = (a) => { items.value = items.value.map((t) => (t.actions?.some((x) => x.id === a.id) ? { ...t, actions: t.actions.map((x) => (x.id === a.id ? a : x)) } : t)); };
async function stream(path, body) {
  if (busy.value) return;
  busy.value = true;
  const idx = items.value.length;
  items.value = [...items.value, { role: "assistant", texts: [], tools: [], steps: [], actions: [], done: false, tokens: 0 }];
  const upd = (fn) => { const l = [...items.value]; l[idx] = fn({ ...l[idx] }); items.value = l; };
  try {
    const r = await authFetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    await readNdjson(r, (ev) => {
      if (ev.type === "start") setConv(ev.conversation_id);
      else if (ev.type === "step") upd((t) => ({ ...t, steps: [...t.steps, ev] }));
      else if (ev.type === "usage") upd((t) => ({ ...t, tokens: t.tokens + (ev.input || 0) + (ev.output || 0) }));
      else if (ev.type === "text") upd((t) => ({ ...t, texts: [...t.texts, ev.text] }));
      else if (ev.type === "pending") upd((t) => ({ ...t, actions: [...t.actions, ev.action] }));
      else if (ev.type === "action") { replaceAction(ev.action); loadLog(); if (ev.action.status === "approved") invalidate(); }
      else if (ev.type === "error") upd((t) => ({ ...t, texts: [...t.texts, `❌ ${ev.detail}`] }));
    });
  } catch (e) { upd((t) => ({ ...t, texts: [...t.texts, `❌ ${e.message}`] })); }
  finally { upd((t) => ({ ...t, done: true })); busy.value = false; loadConvs(); }
}
function sendMsg(text) {
  text = text.trim();
  if (!text || busy.value) return;
  items.value = [...items.value, { role: "user", text }];
  stream("/api/agent/chat", { message: text, conversation_id: convId.value ? Number(convId.value) : null, model_id: model.value || null });
}
const decide = (a, approve) => stream("/api/agent/confirm", { conversation_id: a.conversation_id, action_id: a.id, approve });
async function undo(a) {
  if (!(await ask({ title: "Annullare questa modifica?", text: "Il dato torna com'era prima della conferma.", ok: "Annulla modifica" }))) return;
  try { const out = await (await authFetch(`/api/agent/actions/${a.id}/undo`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).json(); replaceAction(out); loadLog(); invalidate(); notify("Modifica annullata"); }
  catch (e) { fail("Non riuscito", e); }
}

const Details = ({ details }) => details?.length ? html`<ul>${details.map((d) => (d && typeof d === "object" ? html`<li><b>${d.label}:</b><ul>${(d.items || []).map((x) => html`<li>${x}</li>`)}</ul></li>` : html`<li>${d}</li>`))}</ul>` : null;
function ActionCard({ a, decideFn = decide }) {
  return html`<div class="action ${a.status}">
    <div class="action-h"><b>${a.title}</b><span class="tag">${STATUS[a.status] || a.status}</span></div>
    <${Details} details=${a.details} />
    ${a.error && a.status === "failed" && html`<p class="note" style="color:var(--danger)">${a.error}</p>`}
    ${a.status === "pending" && html`<div class="actions" style="justify-content:flex-start"><button class="btn sm" disabled=${busy.value} onClick=${() => decideFn(a, false)}>Annulla</button><button class="btn sm primary" disabled=${busy.value} onClick=${() => decideFn(a, true)}>Conferma</button></div>`}
    ${a.can_undo && html`<div class="actions" style="justify-content:flex-start"><button class="btn sm" onClick=${() => undo(a)}>Annulla modifica</button></div>`}</div>`;
}

function Chat() {
  const list = items.value, end = useRef(), [q, setQ] = useState("");
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [list]);
  const ms = models.value;
  return html`<div class="ai-body">
      ${ms && !ms.models.some((m) => m.available) && html`<div class="notice">Nessun modello disponibile: imposta <code>GEMINI_API_KEY</code> nel file <code>.env</code>.</div>`}
      ${!list.length && html`<p class="note">Chiedi qualcosa sui tuoi allenamenti, sul sonno e sui pasti. Le modifiche ai dati chiedono sempre conferma.</p>
        <div class="chips">${EXAMPLES.map((e) => html`<button class="chip" onClick=${() => sendMsg(e)}>${e}</button>`)}</div>`}
      ${list.map((t, i) => t.role === "user" ? html`<div class="msg me" key=${i}><div class="bubble">${t.text}</div></div>` : html`<div class="msg" key=${i}>
        ${t.tools?.length > 0 && html`<div class="muted small">🔧 ${t.tools.join(", ")}</div>`}
        ${t.steps.length > 0 && html`<details open=${!t.done}><summary class="muted small">${t.done ? `${t.steps.length} passi${t.tokens ? ` · ${t.tokens.toLocaleString("it-IT")} token` : ""}` : "Passi"}</summary><${Steps} steps=${t.steps} running=${!t.done} /></details>`}
        ${!t.done && !t.steps.length && !t.texts.length && html`<div class="muted small">Ci penso…</div>`}
        ${t.texts.map((x) => html`<div class="bubble"><${Md} text=${x} /></div>`)}
        ${t.actions.map((a) => html`<${ActionCard} a=${a} key=${a.id} />`)}</div>`)}
      <div ref=${end}></div></div>
    <form class="ai-input" onSubmit=${(e) => { e.preventDefault(); sendMsg(q); setQ(""); }}>
      <textarea rows="1" value=${q} onInput=${(e) => setQ(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMsg(q); setQ(""); } }}
        placeholder="Chiedi o fai registrare qualcosa…" aria-label="Messaggio" disabled=${busy.value} autoFocus></textarea>
      <button class="btn primary" disabled=${busy.value || !q.trim()} aria-label="Invia"><${Icon} name="send" /></button></form>`;
}

function Proposals() {
  const list = proposals.value, out = decided.value;
  const decideP = async (p, approve) => {
    try { const a = await (await authFetch(`/api/agent/proposals/${p.id}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ approve }) })).json();
      decided.value = { ...decided.value, [p.id]: a }; if (a.status === "approved") { invalidate(); notify("Proposta approvata"); } else if (a.status === "failed") fail("Non riuscita", a.error || "errore"); loadLog();
    } catch (e) { fail("Non riuscito", e); }
  };
  return html`<div class="ai-body">
    <p class="note">Modifiche chieste da client MCP esterni (es. Claude Desktop). Non cambia niente finché non le approvi. Quelle approvate si annullano dal registro.</p>
    ${!list.length && html`<div class="empty">Nessuna proposta in attesa.</div>`}
    ${list.map((p) => { const o = out[p.id]; return html`<div class="action ${o ? o.status : "pending"}" key=${p.id}>
      <div class="action-h"><b>${p.title}</b><span class="tag">${o ? STATUS[o.status] || o.status : "in attesa"}</span></div><${Details} details=${p.details} />
      ${(o?.error || p.error) && html`<p class="note" style="color:var(--danger)">${o?.error || p.error}</p>`}
      <p class="note">Proposta del ${F.shortY.format(new Date(p.created_at))} alle ${F.time.format(new Date(p.created_at))} · ${p.tool}</p>
      ${!o && html`<div class="actions" style="justify-content:flex-start"><button class="btn sm" onClick=${() => decideP(p, false)}>Rifiuta</button><button class="btn sm primary" onClick=${() => decideP(p, true)}>Approva</button></div>`}</div>`; })}</div>`;
}
function Log() {
  const l = log.value;
  return html`<div class="ai-body"><p class="note">Le modifiche fatte dall'assistente e dalle proposte approvate. Quelle recenti si possono annullare.</p>
    ${l == null ? html`<div class="empty">Caricamento…</div>` : l.length ? l.map((a) => html`<${ActionCard} a=${a} key=${a.id} />`) : html`<div class="empty">Nessuna modifica fatta dall'assistente.</div>`}</div>`;
}

export function Assistant() {
  const o = open.value, t = tab.value, n = waiting.value;
  const [hash, setHash] = useState(location.hash);
  useEffect(() => { const h = () => setHash(location.hash); addEventListener("hashchange", h); const k = (e) => e.key === "Escape" && (open.value = false); addEventListener("keydown", k);
    loadProposals(); return () => { removeEventListener("hashchange", h); removeEventListener("keydown", k); }; }, []);
  useEffect(() => { if (o) init(); }, [o]);
  if (hash.startsWith("#/gym/session") && !o) return null;      // during the workout it does not cover the buttons
  const delConv = async () => { if (!convId.value || !(await ask({ title: "Eliminare questa chat?", text: "Il registro delle modifiche resta.", ok: "Elimina", danger: true }))) return;
    try { await authFetch(`/api/agent/conversations/${convId.value}`, { method: "DELETE" }); } catch (_) {} await openConv(""); loadConvs(); };
  return html`${!o && html`<button class="ai-fab" onClick=${() => (open.value = true)} aria-label="Apri l'assistente"><${Icon} name="spark" size=${18} /> Assistente${n > 0 && html`<span class="badge">${n}</span>`}</button>`}
    ${o && html`<aside class="ai-dock" aria-label="Assistente IA">
      <div class="ai-head"><b><${Icon} name="spark" /> Assistente</b>
        ${models.value && html`<select class="field" value=${model.value} onChange=${(e) => setModel(e.target.value)} aria-label="Modello">
          ${models.value.models.map((m) => html`<option value=${m.id} disabled=${!m.available}>${m.label}${m.allow_write ? "" : " (sola lettura)"}</option>`)}</select>`}
        <${IconBtn} icon="x" tip="Chiudi" onClick=${() => (open.value = false)} /></div>
      <div class="ai-tabs"><button class=${t === "chat" ? "on" : ""} onClick=${() => (tab.value = "chat")}>Chat</button>
        <button class=${t === "prop" ? "on" : ""} onClick=${() => { tab.value = "prop"; loadProposals(); }}>Proposte${n > 0 && html` <span class="badge">${n}</span>`}</button>
        <button class=${t === "log" ? "on" : ""} onClick=${() => { tab.value = "log"; loadLog(); }}>Registro</button>
        ${t === "chat" && html`<span style="flex:1"></span><select class="field" style="max-width:150px;font-size:.78rem" value=${convId.value} onChange=${(e) => openConv(e.target.value)} aria-label="Chat">
            <option value="">+ Nuova chat</option>${convs.value.map((c) => html`<option value=${String(c.id)}>${c.title || `Chat ${c.id}`}</option>`)}</select>
          ${convId.value && html`<${IconBtn} icon="trash" kind="danger" tip="Elimina la chat" onClick=${delConv} />`}`}</div>
      ${t === "chat" ? html`<${Chat} />` : t === "prop" ? html`<${Proposals} />` : html`<${Log} />`}
    </aside>`}`;
}
// opening from code (Dashboard card, #/ai address)
window.nxOpenAssistant = (text) => { open.value = true; tab.value = "chat"; if (text) init().then(() => sendMsg(text)); };
