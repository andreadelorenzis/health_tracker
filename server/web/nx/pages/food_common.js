// Pasti: store condiviso (Registro, I miei pasti, Dashboard, assistente) e finestre comuni.
import { html, signal, computed, effect, batch, useState, useEffect, ls, todayKey, addDays, dateOf, cap, n0, n1, short, localInput,
  getJson, authFetch, authJson, send, invalidate, version, appConfig, getToken, readNdjson, notify, fail, later, ask,
  Dialog, IconBtn, Icon, Kv } from "../lib.js";

export const MACROS = ["calories", "protein", "carbs", "fat", "fiber"];
export const LABEL = { calories: "Calorie", protein: "Proteine", carbs: "Carboidrati", fat: "Grassi", fiber: "Fibre" };
export const UNIT = { calories: "kcal", protein: "g", carbs: "g", fat: "g", fiber: "g" };
export const MEAL_TYPES = ["colazione", "spuntino mattina", "pranzo", "spuntino pomeriggio", "cena", "spuntino sera"];
export const fmtK = (k, v) => (k === "calories" ? n0(v) : n1(v));
// obiettivi predefiniti per un adulto medio (assunzioni di riferimento UE, fibre EFSA): valgono dove l'utente non ha messo un valore
export const DEFAULT_GOALS = { calories: 2000, protein: 50, carbs: 260, fat: 70, fiber: 25 };

// ---------- valori di una voce ----------
export const gPerUnit = (it) => (it.amount ? it.amount_g / it.amount : 0);
export const gramsFor = (it, amount) => (it.unit === "g" ? amount : it.unit === "mg" ? amount / 1000 : amount * (it.g_per_unit ?? gPerUnit(it)));
export const itemVal = (it, k) => ((it[`base_${k}_100g`] || 0) * (it.amount_g || 0)) / 100;
export const itemVals = (it) => Object.fromEntries(MACROS.map((k) => [k, itemVal(it, k)]));
export const sumVals = (items) => Object.fromEntries(MACROS.map((k) => [k, items.reduce((a, it) => a + itemVal(it, k), 0)]));
export const qty = (amount, unit) => `${n1(amount)} ${unit}`;
export const qtyLabel = (i) => `${qty(i.amount, i.unit)}${i.unit !== "g" && i.amount_g && i.kind !== "supplement" ? ` (≈${n0(i.amount_g)} g)` : ""}`;
export const guessMealType = (d = new Date()) => { const h = d.getHours() + d.getMinutes() / 60; return h < 5 ? "spuntino sera" : h < 10 ? "colazione" : h < 12 ? "spuntino mattina" : h < 15 ? "pranzo" : h < 19 ? "spuntino pomeriggio" : h < 22 ? "cena" : "spuntino sera"; };
export const mealDay = (m) => m.local_time.slice(0, 10);
export const mealTime = (m) => m.local_time.slice(11, 16);

// risultato dell'analisi IA → voce da salvare
export function draftItem(f) {
  const amount = Number(f.amount) || 0, amountG = Number(f.amount_g) || 0;
  return { kind: f.kind === "supplement" ? "supplement" : "food", source: f.source || "db", ref_id: f.ref_id ?? null,
    name: f.name || "?", brand: f.brand || null, amount, unit: f.unit || "g", amount_g: amountG,
    estimated_amount: !!f.estimated_amount, food_group: f.food_group || "", g_per_unit: amount ? amountG / amount : 0,
    ...Object.fromEntries(MACROS.map((m) => [`base_${m}_100g`, Number(f[`base_${m}_100g`]) || 0])) };
}
// grammi di un'unità del catalogo: g/ml/mg dal nome, le altre dalle note («1 capsula ≈ 1 g»)
export function unitGrams(unit, notes) {
  const u = (unit || "g").trim().toLowerCase();
  if (u === "g" || u === "ml") return 1;
  if (u === "mg") return 0.001;
  if (u === "mcg" || u === "µg" || u === "microgrammi") return 0.000001;
  const m = /1\s*[^\d≈=]*?(?:≈|=|~)\s*(\d+(?:[.,]\d+)?)\s*(mg|g)\b/i.exec(notes || "");
  if (!m) return 0;
  const v = Number(m[1].replace(",", "."));
  return m[2].toLowerCase() === "mg" ? v / 1000 : v;
}
// risultato della ricerca (catalogo o DB) → voce
export function rowToItem(r) {
  const isCat = r.source === "catalog", unit = isCat ? r.default_unit || "g" : "g";
  const amount = isCat && r.default_amount ? r.default_amount : unit === "g" ? 100 : 1, gpu = unitGrams(unit, r.notes);
  return { kind: r.kind === "supplement" ? "supplement" : "food", source: r.source || "db", ref_id: r.id ?? null, name: r.name, brand: r.brand || null,
    amount, unit, amount_g: amount * gpu, estimated_amount: false, g_per_unit: gpu, food_group: r.food_group || "",
    ...Object.fromEntries(MACROS.map((m) => [`base_${m}_100g`, Number(r[`${m}_100g`]) || 0])) };
}
// voce non trovata nel database: calorie e macro stimati dall'IA
export const aiTag = (it) => (it.source === "ai" ? html`<span class="tag est" title="Alimento non trovato nel database né nel catalogo: calorie e macro stimati dall'IA">stimato</span>` : "");
export const setAmount = (it, amount) => { const a = Math.max(0, amount); const g = gramsFor(it, a); return { ...it, amount: a, amount_g: g, estimated_amount: it.unit === "g" ? false : it.estimated_amount }; };
export const cleanItem = ({ g_per_unit, id, calories, protein, carbs, fat, fiber, ...it }) => it;

// ---------- store ----------
export const meals = signal(null);      // ultimi pasti (con voci)
export const daily = signal(null);      // totali per giorno, 90 giorni
export const catalog = signal(null);    // { items, taken_today }
export const goalsData = signal(null);  // /api/food/goals
export const cfg = signal(null);
let loaded = false, loading = null;
export async function loadFood() {
  loading ||= Promise.all([getJson("/api/meals?limit=400"), getJson("/api/meals/daily?days=90"), getJson("/api/food/catalog"), getJson("/api/food/goals?days=7"), appConfig()])
    .then(([m, d, c, g, k]) => { batch(() => { meals.value = m.meals; daily.value = d.days; catalog.value = c; goalsData.value = g; cfg.value = k; }); loaded = true; })
    .finally(() => { loading = null; });
  return loading;
}
// dopo ogni scrittura (anche dell'assistente o di un'altra pagina) i dati si ricaricano, se sono già stati letti
let lastV = version.peek();
effect(() => { const v = version.value; if (v !== lastV) { lastV = v; if (loaded) loadFood().catch(() => {}); } });

// gli obiettivi arrivano completi dal server: i macro non impostati si dividono le kcal che avanzano (insights.fill_targets)
export const GOAL_TYPES = { healthy: "Dieta sana (default)", cut: "Dimagrire", maintain: "Mantenere il peso", bulk: "Mettere su massa" };
export const goals = computed(() => {
  const gd = goalsData.value, t = gd?.targets || {}, defs = gd?.defaults || {};
  const kcal = t.calories || DEFAULT_GOALS.calories, r = kcal / DEFAULT_GOALS.calories;
  const out = {}, isDef = {};
  for (const k of MACROS) { out[k] = t[k] || (k === "calories" ? kcal : Math.round(DEFAULT_GOALS[k] * r)); isDef[k] = gd?.defaults ? !!defs[k] : !t[k]; }
  return { ...out, isDef, allDef: MACROS.every((k) => isDef[k]), type: gd?.goals?.goal || "healthy" };
});
export const supplements = computed(() => (catalog.value?.items || []).filter((c) => c.kind === "supplement"));
export const foods = computed(() => (catalog.value?.items || []).filter((c) => c.kind !== "supplement"));
// voce già nel catalogo: registrata dal catalogo, o con lo stesso nome e tipo
export const inCatalog = (i) => (catalog.value?.items || []).some((c) => i.ref_id === `catalog:${c.id}` || (c.kind === i.kind && c.name.trim().toLowerCase() === i.name.trim().toLowerCase()));

// modifica locale immediata di una voce (la pagina si aggiorna subito), poi il server
export function patchItemLocal(id, fn) {
  meals.value = meals.value.map((m) => (m.items.some((i) => i.id === id) ? withTotals({ ...m, items: m.items.map((i) => (i.id === id ? fn(i) : i)) }) : m));
}
const withTotals = (m) => ({ ...m, totals: sumVals(m.items) });
export async function saveItem(it, body) {
  try { await send("PATCH", `/api/meal-items/${it.id}`, body); } catch (e) { fail("Modifica non salvata", e); invalidate(); }
}
// sposta una voce in un altro pasto: subito nella pagina, poi il server (se il pasto di partenza resta vuoto sparisce)
export async function moveItem(itemId, mealId) {
  const old = meals.value, it = old.flatMap((m) => m.items).find((i) => i.id === itemId);
  if (!it) return;
  meals.value = old.map((m) => (m.id === mealId ? withTotals({ ...m, items: [...m.items, it] }) : m.items.some((i) => i.id === itemId) ? withTotals({ ...m, items: m.items.filter((i) => i.id !== itemId) }) : m)).filter((m) => m.items.length);
  try { await send("POST", `/api/meal-items/${itemId}/move`, { meal_id: mealId }); }
  catch (e) { meals.value = old; fail("Non spostato", e); }
}
export function removeItem(it) {
  const old = meals.value;
  later(`${it.name} rimosso`, {
    apply: () => { meals.value = old.map((m) => withTotals({ ...m, items: m.items.filter((i) => i.id !== it.id) })).filter((m) => m.items.length); },
    revert: () => { meals.value = old; },
    commit: () => authFetch(`/api/meal-items/${it.id}`, { method: "DELETE" }),
  });
}
export function removeMeal(m) {
  const old = meals.value;
  later(`${cap(m.meal_type || "pasto")} delle ${mealTime(m)} eliminato`, {
    apply: () => { meals.value = old.filter((x) => x.id !== m.id); },
    revert: () => { meals.value = old; },
    commit: () => authFetch(`/api/meals/${m.id}`, { method: "DELETE" }),
  });
}
// registrazione da catalogo, pasto salvato o voce dello storico: il server unisce al pasto dello stesso tipo di quel giorno
export async function logAndReport(path, body, what) {
  const out = await send("POST", path, body);
  const at = out.meal.local_time || out.meal.eaten_at;
  notify(`${what}: ${out.created ? "nuovo pasto" : "aggiunto al pasto"} ${out.meal.meal_type}, ${short(at.slice(0, 10))} ${at.slice(11, 16)}`);
  return out;
}

// ---------- finestra «dove registrare» ----------
export const logState = signal(null);
// apre la finestra e risolve con { day, meal_type, time, amount | factor } o null
export const logDialog = (opts) => new Promise((resolve) => { logState.value = { ...opts, resolve }; });
export function LogDialog() {
  const s = logState.value;
  const [f, setF] = useState(null);
  useEffect(() => { setF(s ? { meal_type: s.mealType || guessMealType(), day: s.day || todayKey(), time: "", amount: s.amount ?? "", factor: 1 } : null); }, [s]);
  if (!s || !f) return null;
  const close = (v) => { logState.value = null; s.resolve(v); };
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const submit = () => { const b = { day: f.day || null, meal_type: f.meal_type, time: f.time || null }; if (s.amount !== undefined) b.amount = Number(f.amount) || null; if (s.factor) b.factor = Number(f.factor) || 1; close(b); };
  return html`<${Dialog} title=${s.title} onClose=${() => close(null)} onSubmit=${submit}>
    <label>Pasto <select class="field" id="lg-type" value=${f.meal_type} onChange=${set("meal_type")}>${MEAL_TYPES.map((x) => html`<option value=${x}>${x}</option>`)}</select></label>
    <div class="f2"><label>Giorno <input class="field" id="lg-day" type="date" value=${f.day} onChange=${set("day")} required /></label>
      <label>Ora <input class="field" id="lg-time" type="time" value=${f.time} onChange=${set("time")} /></label></div>
    <p class="note">Senza ora: l'orario tipico del pasto. Se quel giorno c'è già un pasto dello stesso tipo, si aggiunge a quello.</p>
    ${s.amount !== undefined && html`<label>Quantità <span style="display:flex;gap:6px;align-items:center"><input class="field numin" id="lg-amt" type="number" min="0" step="any" value=${f.amount} onInput=${set("amount")} required style="width:120px" /> <span class="mono">${s.unit || ""}</span></span></label>`}
    ${s.factor && html`<label>Porzione <select class="field" id="lg-factor" value=${f.factor} onChange=${set("factor")}>
      ${[[0.5, "metà"], [1, "normale"], [1.5, "una volta e mezza"], [2, "doppia"]].map(([v, l]) => html`<option value=${v}>${l}</option>`)}</select></label>
      ${s.items && html`<p class="note">${s.items.map((i) => `${i.name} ${qty(i.amount * f.factor, i.unit)}`).join(" · ")}</p>`}`}
    <div class="actions"><button type="button" class="btn" onClick=${() => close(null)}>Annulla</button><button class="btn primary">Registra</button></div><//>`;
}
export async function logCatalog(c, day) {
  const where = await logDialog({ title: `Registra ${c.name}`, amount: c.default_amount || (c.default_unit === "g" ? 100 : ""), unit: c.default_unit, day });
  if (!where) return;
  try { await logAndReport(`/api/food/catalog/${c.id}/apply`, where, c.name); } catch (e) { fail("Registrazione non riuscita", e); }
}

// ---------- obiettivi ----------
export const goalsOpen = signal(false);
export function GoalsDialog() {
  const open = goalsOpen.value;
  const [f, setF] = useState({});
  useEffect(() => { if (open) setF({ goal: "healthy", ...(goalsData.value?.goals || {}) }); }, [open]);
  if (!open) return null;
  const g = goals.value, w = goalsData.value?.weight_kg;
  const close = () => (goalsOpen.value = false);
  const num = (k, label, step, ph) => html`<label>${label}<input class="field" id="g-${k}" type="number" step=${step} value=${f[k] ?? ""} placeholder=${ph}
    onInput=${(e) => setF({ ...f, [k]: e.target.value === "" ? null : Number(e.target.value) })} /></label>`;
  const save = async () => {
    const body = { goal: f.goal || "healthy" };
    for (const k of ["target_rate_pct", "calories", "protein_g_per_kg", "protein_g", "carbs_g", "fat_g", "fiber_g"]) if (f[k] != null && f[k] !== "") body[k] = Number(f[k]);
    try { await send("PUT", "/api/food/goals", body); close(); notify("Obiettivi aggiornati"); } catch (e) { fail("Obiettivi non salvati", e); }
  };
  return html`<${Dialog} title="Obiettivi nutrizionali" onClose=${close} onSubmit=${save}>
    <label>Obiettivo <select class="field" id="g-goal" value=${f.goal || "healthy"} onChange=${(e) => setF({ ...f, goal: e.target.value })}>
      ${Object.entries(GOAL_TYPES).map(([k, l]) => html`<option value=${k}>${l}</option>`)}</select></label>
    ${num("target_rate_pct", "Variazione di peso voluta, % del peso a settimana (vuoto = tipica)", 0.05, "es. −0,5")}
    ${num("calories", "Calorie al giorno (kcal)", 50, `predefinito ${DEFAULT_GOALS.calories}`)}
    <div class="f2">${num("protein_g_per_kg", `Proteine g/kg${w ? ` (peso ${n1(w)} kg)` : " (serve un peso)"}`, 0.1, "es. 1,8")}${num("protein_g", "…oppure g fissi", 5, `${g.protein}`)}</div>
    <div class="f2">${num("carbs_g", "Carboidrati (g)", 5, `${g.carbs}`)}${num("fat_g", "Grassi (g)", 5, `${g.fat}`)}</div>
    ${num("fiber_g", "Fibre (g)", 1, `${g.fiber}`)}
    <p class="note">Senza niente di impostato valgono i valori della dieta sana per un adulto medio (riferimenti UE: 2000 kcal, proteine 50 g, carboidrati 260 g, grassi 70 g, fibre 25 g). Se imposti le calorie o alcuni macro, quelli lasciati vuoti si dividono le kcal che avanzano, così proteine, carboidrati e grassi sommano sempre alle calorie. Se indichi i g/kg, valgono quelli. Con «Dieta sana» il punteggio non conta le calorie predefinite, che non sono il tuo fabbisogno.</p>
    <div class="actions"><button type="button" class="btn" onClick=${() => setF({ goal: f.goal || "healthy" })}>Svuota i campi</button><span style="flex:1"></span>
      <button type="button" class="btn" onClick=${close}>Annulla</button><button class="btn primary">Salva</button></div><//>`;
}

// ---------- aggiunta di alimenti: ricerca nel catalogo/DB o frase analizzata dall'IA ----------
export function AddItems({ onAdd }) {
  const [q, setQ] = useState(""), [results, setResults] = useState([]), [steps, setSteps] = useState(null), [busy, setBusy] = useState(false);
  const search = async () => {
    const s = q.trim(); if (s.length < 2) return;
    setBusy(true);
    try { const r = await authJson(`/api/food/search?q=${encodeURIComponent(s)}`); setResults(r.results.slice(0, 10)); if (!r.results.length) notify("Nessun risultato"); }
    catch (e) { fail("Ricerca non riuscita", e); } finally { setBusy(false); }
  };
  const phrase = async () => {
    const text = q.trim(); if (text.length < 3) return;
    setBusy(true); setSteps([]);
    let found = null, failed = null;
    try {
      const r = await authFetch("/api/food/analyze", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: text }) });
      await readNdjson(r, (ev) => { if (ev.type === "step") setSteps((x) => [...(x || []), ev]); else if (ev.type === "error") failed = ev.detail; else if (ev.type === "result") found = ev.foods; });
    } catch (e) { failed = e.message; }
    setBusy(false);
    if (found?.length) { onAdd(found.map(draftItem)); setSteps(null); setQ(""); }
    else setSteps((x) => [...(x || []), { icon: "❌", text: failed || "Nessun alimento riconosciuto", level: "error" }]);
  };
  return html`<div style="display:grid;gap:8px">
    <div style="display:flex;gap:8px;flex-wrap:wrap"><input class="field" style="flex:1;min-width:200px" value=${q} onInput=${(e) => setQ(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); search(); } }} placeholder="Cerca un alimento (es. yogurt greco) o scrivi una frase con le quantità" aria-label="Cerca" />
      <button type="button" class="btn" disabled=${busy} onClick=${search}>Cerca</button>
      <button type="button" class="btn" disabled=${busy || !cfg.value?.food_enabled} onClick=${phrase} title="Descrivi gli alimenti con una frase: l'IA li trova e calcola le quantità">✨ Frase</button></div>
    ${steps && html`<${Steps} steps=${steps} running=${busy} />`}
    ${results.length > 0 && html`<div class="results">${results.map((r) => html`<button type="button" onClick=${() => { onAdd([rowToItem(r)]); setResults([]); setQ(""); }}>
      <b>${r.name}</b>${r.brand ? ` · ${r.brand}` : ""} <small>${r.source === "catalog" ? "i miei alimenti · " : ""}${n0(r.calories_100g)} kcal/100 g · P ${n1(r.protein_100g)}</small></button>`)}</div>`}
  </div>`;
}
export const Steps = ({ steps, running }) => html`<div class="log ${running ? "running" : ""}">${steps.map((s) => html`<div class=${s.level === "error" ? "err" : ""}><span class="t">${s.t != null ? `+${Number(s.t).toFixed(1)}s ` : ""}</span>${s.icon || ""} ${s.text}</div>`)}</div>`;

// tabella modificabile di voci (bozza dell'analisi, pasto salvato, nuove voci di un pasto)
export function ItemsTable({ items, onChange, macros = MACROS }) {
  const t = sumVals(items);
  return html`<div class="scroll"><table class="wide">
    <thead><tr><th>Alimento</th><th class="n">Quantità</th>${macros.map((k) => html`<th class="n">${k === "calories" ? "kcal" : LABEL[k][0]}</th>`)}<th></th></tr></thead>
    <tbody>${items.map((it, i) => html`<tr key=${i}>
      <td class="name">${it.name}${it.brand ? html` <span class="muted">· ${it.brand}</span>` : ""}${it.kind === "supplement" ? html`<span class="tag">integr.</span>` : ""}${it.source === "catalog" ? html`<span class="tag acc">i miei</span>` : ""}${aiTag(it)}</td>
      <td class="n"><input class="field numin" type="number" min="0" step="any" value=${it.amount} onChange=${(e) => onChange(items.map((x, j) => (j === i ? setAmount(x, Number(e.target.value) || 0) : x)))} aria-label="Quantità di ${it.name}" />
        <span class="muted mono"> ${it.unit}</span>${it.unit !== "g" && it.kind !== "supplement" && it.amount_g ? html` <small class="muted">≈${n0(it.amount_g)} g</small>` : ""}</td>
      ${macros.map((k) => html`<td class="n">${fmtK(k, itemVal(it, k))}</td>`)}
      <td><${IconBtn} icon="x" kind="danger" tip="Togli" onClick=${() => onChange(items.filter((_, j) => j !== i))} /></td></tr>`)}</tbody>
    ${items.length > 0 && html`<tbody><tr class="total"><td>Totale</td><td></td>${macros.map((k) => html`<td class="n">${fmtK(k, t[k])}</td>`)}<td></td></tr></tbody>`}
  </table></div>`;
}

// ---------- modifica di un pasto: tipo, giorno e ora, nuove voci ----------
export const mealEdit = signal(null);
export function MealDialog() {
  const m = mealEdit.value;
  const [f, setF] = useState(null);
  useEffect(() => { setF(m ? { meal_type: m.meal_type || "", at: m.local_time.slice(0, 16), added: [] } : null); }, [m]);
  if (!m || !f) return null;
  const close = () => (mealEdit.value = null);
  const save = async () => {
    try {
      await send("PATCH", `/api/meals/${m.id}`, { eaten_at: f.at, meal_type: f.meal_type || null }, { refresh: !f.added.length });
      if (f.added.length) await send("POST", `/api/meals/${m.id}/items`, { items: f.added.map(cleanItem) });
      close(); notify("Pasto aggiornato");
    } catch (e) { fail("Pasto non salvato", e); }
  };
  return html`<${Dialog} wide title=${`Modifica ${m.meal_type || "pasto"}`} onClose=${close} onSubmit=${save}>
    <div class="f2"><label>Pasto <select class="field" id="me-type" value=${f.meal_type} onChange=${(e) => setF({ ...f, meal_type: e.target.value })}><option value="">(nessuno)</option>${MEAL_TYPES.map((x) => html`<option value=${x}>${x}</option>`)}</select></label>
      <label>Giorno e ora <input class="field" id="me-at" type="datetime-local" value=${f.at} onChange=${(e) => e.target.value && setF({ ...f, at: e.target.value })} required /></label></div>
    <div><div class="lab-up">Aggiungi alimenti</div><${AddItems} onAdd=${(items) => setF((x) => ({ ...x, added: [...x.added, ...items] }))} /></div>
    ${f.added.length > 0 && html`<${ItemsTable} items=${f.added} onChange=${(added) => setF({ ...f, added })} />`}
    <p class="note">Quantità, nome e valori di un alimento già nel pasto si cambiano toccandolo.</p>
    <div class="actions"><button type="button" class="btn" onClick=${close}>Annulla</button><button class="btn primary">Salva</button></div><//>`;
}

// ---------- pannello di un alimento: quantità, nome, valori per 100 g e azioni ----------
export const editingItem = signal(null);    // id della voce aperta
export function ItemSheet() {
  const id = editingItem.value;
  const all = meals.value || [];
  const it = id && all.flatMap((m) => m.items).find((i) => i.id === id);
  const [name, setName] = useState(""), [per, setPer] = useState(null), [openPer, setOpenPer] = useState(false);
  useEffect(() => { if (it) { setName(it.name); setPer(Object.fromEntries(MACROS.map((k) => [k, it[`base_${k}_100g`]]))); setOpenPer(false); } }, [id]);
  useEffect(() => { const k = (e) => e.key === "Escape" && (editingItem.value = null); addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, []);
  if (!it || !per) return null;
  const close = () => (editingItem.value = null);
  const v = itemVals(it), max = it.unit === "pz" ? Math.max(6, it.amount * 2) : it.unit === "mg" ? Math.max(1000, it.amount * 2) : Math.max(300, it.amount * 2);
  const stepOf = it.unit === "pz" ? 0.5 : it.unit === "mg" ? 50 : it.amount >= 100 ? 10 : 5;
  const setAmt = (a) => { a = Math.max(0, Math.round(a * 10) / 10); patchItemLocal(it.id, (x) => setAmount(x, a)); clearTimeout(ItemSheet.t); ItemSheet.t = setTimeout(() => saveItem(it, { amount: a }), 500); };
  const saveName = () => { const n = name.trim(); if (n && n !== it.name) { patchItemLocal(it.id, (x) => ({ ...x, name: n })); saveItem(it, { name: n }); } };
  const savePer = () => { const body = Object.fromEntries(MACROS.map((k) => [`base_${k}_100g`, Number(per[k]) || 0])); patchItemLocal(it.id, (x) => ({ ...x, ...body })); saveItem(it, body); notify("Valori per 100 g aggiornati"); };
  // il form di registrazione prende il posto del pannello
  const logAgain = async () => { const x = it; close(); const where = await logDialog({ title: `Registra ${x.name}`, amount: x.amount, unit: x.unit }); if (where) { try { await logAndReport(`/api/meals/items/${x.id}/log`, where, x.name); } catch (e) { fail("Registrazione non riuscita", e); } } };
  // salva nel catalogo con il nome che ha; il pannello resta aperto e il pulsante diventa evidenziato
  const toCatalog = async () => {
    const where = it.kind === "supplement" ? "integratori" : "alimenti";
    try { await send("POST", `/api/meals/items/${it.id}/to-catalog`, { name: it.name }); notify(`${it.name} tra i miei ${where}`); } catch (e) { fail("Non aggiunto", e); }
  };
  return html`<div class="sheet-bg" onClick=${close}></div>
    <div class="sheet" role="dialog" aria-label="Modifica ${it.name}">
      <input class="sheet-name" id="sh-name" value=${name} onInput=${(e) => setName(e.target.value)} onBlur=${saveName} onKeyDown=${(e) => e.key === "Enter" && e.target.blur()} aria-label="Nome" />
      ${it.brand && html`<div class="muted small">${it.brand}</div>`}
      <div class="amount"><button onClick=${() => setAmt(it.amount - stepOf)} aria-label="Meno">−</button><span class="n">${n1(it.amount)}<small> ${it.unit}</small></span>
        <button onClick=${() => setAmt(it.amount + stepOf)} aria-label="Più">+</button></div>
      ${it.unit !== "g" && it.kind !== "supplement" && it.amount_g ? html`<div class="muted small" style="text-align:center">≈ ${n0(it.amount_g)} g</div>` : ""}
      <input id="sh-range" type="range" min="0" max=${max} step=${stepOf} value=${it.amount} onInput=${(e) => setAmt(Number(e.target.value))} aria-label="Quantità" />
      ${it.kind !== "supplement" && html`<div class="g5">${MACROS.map((k) => html`<div><b>${fmtK(k, v[k])}</b>${k === "calories" ? "kcal" : LABEL[k]}</div>`)}</div>`}
      ${it.kind !== "supplement" && html`<button class="linkbtn" onClick=${() => setOpenPer(!openPer)}>${openPer ? "▴" : "▾"} Valori per 100 g</button>
        ${openPer && html`<div class="f5">${MACROS.map((k) => html`<label class="small muted">${LABEL[k]}<input class="field numin" style="width:100%" type="number" min="0" step="any" value=${per[k] ?? ""} onInput=${(e) => setPer({ ...per, [k]: e.target.value })} /></label>`)}</div>
          <div class="actions"><button class="btn sm" onClick=${savePer}>Salva i valori</button></div>`}`}
      <div class="sheet-acts">
        <button class="btn sm" onClick=${logAgain}><${Icon} name="log" size=${14} /> Registra di nuovo</button>
        ${inCatalog(it) ? html`<button class="btn sm on" disabled title="È già nei miei ${it.kind === "supplement" ? "integratori" : "alimenti"}"><${Icon} name="star" size=${14} /> Nei miei ${it.kind === "supplement" ? "integratori" : "alimenti"}</button>`
          : html`<button class="btn sm" onClick=${toCatalog}><${Icon} name="star" size=${14} /> Ai miei ${it.kind === "supplement" ? "integratori" : "alimenti"}</button>`}
        <span style="flex:1"></span>
        <button class="btn sm" style="color:var(--danger)" onClick=${() => { removeItem(it); close(); }}>Rimuovi</button>
        <button class="btn sm primary" onClick=${close}>Fatto</button></div>
    </div>`;
}

// finestre dei Pasti montate in ogni pagina che le usa
export const FoodOverlays = () => html`<${LogDialog} /><${GoalsDialog} /><${MealDialog} /><${ItemSheet} />`;
