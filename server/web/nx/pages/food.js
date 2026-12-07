// Meals → Log.
import { html, signal, effect, useState, useEffect, useRef, ls, todayKey, addDays, dateOf, cap, n0, n1, short, dayName, F,
  authFetch, authJson, send, invalidate, appConfig, getToken, notify, fail, ask,
  PageHead, Panel, Seg, Ring, Meter, Spark, Loading, IconBtn, Icon } from "../lib.js";
import { MACROS, LABEL, aiTag, GOAL_TYPES, MEAL_TYPES, fmtK, itemVal, itemVals, sumVals, qtyLabel, setAmount, cleanItem, draftItem, mealDay, mealTime,
  meals, daily, catalog, goalsData, goals, cfg, supplements, foods, loadFood, patchItemLocal, saveItem, removeItem, removeMeal,
  logCatalog, goalsOpen, mealEdit, editingItem, Steps, ItemsTable, FoodOverlays, moveItem } from "./food_common.js";
import Sortable from "sortablejs";

export const TABS = [["#/food", "Registro"], ["#/food/saved", "I miei pasti"], ["#/food/stats", "Analisi"]];
const MAX_CHIPS = 8;
export const day = signal(todayKey());
const view = signal(ls.get("foodView", "timeline"));

// ---------- analysis: runs on the server, here it is read at intervals and resumed on reload ----------
// the bar's text (typed, dictated or described from a photo) is kept on the device until the meal is saved
const text = signal(ls.get("foodText", ""));
effect(() => ls.set("foodText", text.value.trim() ? text.value : null));
const an = signal(null);        // { status: running|done|error, steps, draft, error }
const job = { id: null, n: 0, gen: 0, saveTimer: null };
function draftFromResult(a) {
  if (a.draft) return a.draft;
  const ms = a.result.meals.map((m) => ({ meal_type: m.meal_type, eaten_at: m.eaten_at, text: m.text, items: m.foods.map(draftItem) }))
    .sort((x, y) => String(x.eaten_at || "").localeCompare(String(y.eaten_at || "")));
  return { text: a.query, meals: ms };
}
function showAnalysis(a, gen) {
  if (gen !== job.gen) return;
  const cur = an.value || { steps: [] };
  const steps = [...cur.steps, ...a.steps];
  job.n = a.n_steps;
  if (a.status === "running") { an.value = { ...cur, status: "running", steps }; setTimeout(() => poll(gen), 800); }
  else if (a.status === "done") {
    const draft = cur.draft && cur.job === a.id ? cur.draft : draftFromResult(a);
    const n = draft.meals.reduce((x, m) => x + m.items.length, 0);
    if (!steps.some((s) => s.done)) steps.push({ icon: "✅", text: `Fatto: ${draft.meals.length > 1 ? `${draft.meals.length} pasti, ` : ""}${n} alimenti da controllare qui sotto`, t: a.result?.t, done: true });
    an.value = { status: "done", steps, draft, job: a.id };
  } else if (a.status === "error") { an.value = { status: "error", steps: [...steps, { icon: "❌", text: a.error || "Analisi non riuscita", level: "error" }] }; closeAnalysis(false); }
}
async function poll(gen) {
  if (gen !== job.gen || !job.id) return;
  try { showAnalysis(await authJson(`/api/food/analyses/${job.id}?after=${job.n}`), gen); }
  catch (_) { if (gen === job.gen) setTimeout(() => poll(gen), 3000); }
}
async function resume() {
  const c = await appConfig();
  if (c.token_required !== false && !getToken()) return;        // do not ask for the token just to open the page
  let a = null;
  try { a = (await authJson("/api/food/analyses/current")).analysis; } catch (_) { return; }
  if (!a || job.id === a.id) return;
  job.id = a.id; job.n = 0;
  const gen = ++job.gen;
  text.value = a.query; an.value = { steps: [] };
  showAnalysis(a, gen);
}
async function analyze() {
  const t = text.value.trim();
  if (t.length < 3) return;
  const gen = ++job.gen;
  an.value = { status: "running", steps: [{ icon: "⏳", text: "Invio al server…" }] };
  try {
    const a = await (await authFetch("/api/food/analyses", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: t }) })).json();
    if (gen !== job.gen) return;
    job.id = a.id; job.n = 0;
    showAnalysis(a, gen);
  } catch (e) { an.value = { status: "error", steps: [...an.value.steps, { icon: "❌", text: e.message, level: "error" }] }; }
}
function closeAnalysis(clear = true) {
  clearTimeout(job.saveTimer);
  const id = job.id;
  job.id = null; job.gen++;
  if (id) authFetch(`/api/food/analyses/${id}/close`, { method: "POST" }).catch(() => {});
  if (clear) an.value = null;
}
function editDraft(fn) {
  const a = an.value, draft = structuredClone(a.draft);
  fn(draft);
  draft.meals = draft.meals.filter((m, i) => m.items.length || draft.meals.length === 1);
  an.value = { ...a, draft };
  if (!job.id) return;
  clearTimeout(job.saveTimer);
  const id = job.id;
  job.saveTimer = setTimeout(() => authFetch(`/api/food/analyses/${id}/draft`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ draft }) }).catch(() => {}), 500);
}
async function saveDraft() {
  const todo = an.value.draft.meals.filter((m) => m.items.length), done = [];
  try {
    for (const m of todo) { await send("POST", "/api/meals", { eaten_at: m.eaten_at, meal_type: m.meal_type, raw_text: m.text, items: m.items.map(cleanItem) }, { refresh: false }); done.push(m); }
    closeAnalysis(); text.value = ""; invalidate();
    notify(done.length > 1 ? `${done.length} pasti salvati` : "Pasto salvato");
    const d = todo[0]?.eaten_at?.slice(0, 10); if (d) day.value = d;
  } catch (e) {
    editDraft((d) => { d.meals = d.meals.filter((m) => !done.some((x) => x.eaten_at === m.eaten_at && x.meal_type === m.meal_type)); });
    fail(done.length ? `${done.length} pasti salvati, gli altri no` : "Salvataggio non riuscito", e);
  }
}

// ---------- dictation: browser recognition where available, otherwise a recording transcribed by the server ----------
const rec = signal(false);
let recognition = null, recorder = null;
function useVoice(fileRef) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const canRecord = window.isSecureContext && navigator.mediaDevices?.getUserMedia && window.MediaRecorder;
  const append = (t) => { text.value = [text.value.trim(), t.trim()].filter(Boolean).join(" "); };
  const addStep = (s) => { an.value = { ...(an.value || { steps: [] }), steps: [...(an.value?.steps || []), s] }; };
  async function transcribe(f) {
    addStep({ icon: "🎙️", text: `Trascrivo l'audio (${Math.round(f.size / 1024)} KB)…` });
    try {
      const fd = new FormData(); fd.append("file", f);
      const { text: t } = await (await authFetch("/api/food/transcribe", { method: "POST", body: fd })).json();
      append(t || "");
      addStep({ icon: "📝", text: t ? "Trascritto: controlla il testo e premi Analizza" : "Nessun testo riconosciuto" });
    } catch (e) { addStep({ icon: "❌", text: `Trascrizione: ${e.message}`, level: "error" }); }
  }
  async function record() {
    if (recorder) { recorder.stop(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (_) { fileRef.current?.click(); return; }
    const mime = ["audio/ogg;codecs=opus", "audio/mp4", "audio/webm;codecs=opus", "audio/webm"].find((m) => MediaRecorder.isTypeSupported(m));
    const r = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined), chunks = [];
    r.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    r.onstop = () => { stream.getTracks().forEach((t) => t.stop()); recorder = null; rec.value = false;
      const type = (r.mimeType || mime || "audio/webm").split(";")[0]; if (chunks.length) transcribe(new File(chunks, `pasto.${type.split("/")[1]}`, { type })); };
    recorder = r; r.start(); rec.value = true; notify("Registro: tocca di nuovo il microfono per fermare");
  }
  const toggle = () => {
    if (recorder) { recorder.stop(); return; }
    if (!(SR && window.isSecureContext)) { canRecord ? record() : fileRef.current?.click(); return; }
    if (recognition) { recognition.stop(); return; }
    const base = text.value.trim();
    recognition = new SR(); recognition.lang = "it-IT"; recognition.interimResults = true;
    recognition.onresult = (e) => { const t = Array.from(e.results).map((x) => x[0].transcript).join(" "); text.value = [base, t.trim()].filter(Boolean).join(" "); };
    recognition.onerror = (e) => { if (e.error === "not-allowed") fileRef.current?.click(); else if (["network", "service-not-allowed", "language-not-supported"].includes(e.error) && canRecord) record(); };
    recognition.onend = () => { recognition = null; rec.value = false; };
    rec.value = true; recognition.start();
  };
  return { toggle, onFile: (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) transcribe(f); } };
}

// ---------- photo: the model (Gemini, or Claude if chosen for the meals) describes the meal, the text goes in the bar to be checked and analyzed ----------
const photoBusy = signal(false);
// phone photos are several MB: shrunk to at most 1600 px as JPEG before upload
async function shrink(f, max = 1600) {
  try {
    const img = await createImageBitmap(f);
    const k = Math.min(1, max / Math.max(img.width, img.height));
    const c = document.createElement("canvas");
    c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    const b = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.85));
    return b ? new File([b], "pasto.jpg", { type: "image/jpeg" }) : f;
  } catch (_) { return f; }                  // format the browser cannot decode (e.g. HEIC): sent as it is
}
async function describePhoto(f) {
  const addStep = (s) => { an.value = { ...(an.value || { steps: [] }), steps: [...(an.value?.steps || []), s] }; };
  photoBusy.value = true;
  addStep({ icon: "📷", text: "Gemini guarda la foto…" });
  try {
    const img = await shrink(f), note = text.value.trim();
    const fd = new FormData(); fd.append("file", img); fd.append("note", note);
    const { text: t } = await (await authFetch("/api/food/photo", { method: "POST", body: fd })).json();
    if (t) text.value = t;
    addStep({ icon: "📝", text: t ? "Descritto: controlla alimenti e grammi, poi premi Analizza" : "Nella foto non ho riconosciuto cibo" });
  } catch (e) { addStep({ icon: "❌", text: `Foto: ${e.message}`, level: "error" }); }
  finally { photoBusy.value = false; }
}

function foodDbNotice(c) {
  const d = (c.downloads || []).find((x) => x.name === "foods_db");
  if (d && d.status !== "ready") {
    if (["waiting", "downloading", "verifying", "installing"].includes(d.status)) return html`Il DB alimenti si sta scaricando (avanzamento in Impostazioni): l'analisi IA si attiva appena è pronto.`;
    if (d.status === "error") return html`Download del DB alimenti non riuscito: ${d.error}. Si riprova al prossimo riavvio del server.`;
    return html`Manca il DB alimenti: imposta <code>FOOD_DB_URL</code> nel file <code>.env</code> (si scarica al primo avvio) e riavvia il container.`;
  }
  return html`Analisi IA non configurata: imposta <code>GEMINI_API_KEY</code> nel file <code>.env</code> e riavvia il container.`;
}

function Cmd() {
  const a = an.value, fileRef = useRef(), photoRef = useRef(), area = useRef();
  const voice = useVoice(fileRef);
  const enabled = cfg.value?.food_enabled;
  useEffect(() => { const k = (e) => { if (e.key === "/" && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) { e.preventDefault(); area.current?.focus(); } }; addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, []);
  useEffect(() => { resume(); }, []);
  // the height follows the text also when it is not typed (photo, dictation, text restored after a reload)
  useEffect(() => { const el = area.current; if (el) { el.style.height = "auto"; el.style.height = `${el.scrollHeight}px`; } }, [text.value]);
  return html`<div style="display:grid;gap:8px">
    ${!enabled && cfg.value && html`<div class="notice">${foodDbNotice(cfg.value)}</div>`}
    <form class="cmd" onSubmit=${(e) => { e.preventDefault(); analyze(); }}>
      <span class="key">/</span>
      <textarea ref=${area} id="meal-text" rows="1" value=${text.value} onInput=${(e) => { text.value = e.target.value; e.target.style.height = "auto"; e.target.style.height = `${e.target.scrollHeight}px`; }}
        onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); analyze(); } }}
        placeholder="Cosa hai mangiato? Scrivi, detta o fotografa; anche più pasti, es. «ieri sera pizza»" aria-label="Cosa hai mangiato"></textarea>
      <button type="button" class="ib ${rec.value ? "rec" : ""}" data-tip=${rec.value ? "Ferma" : "Detta il pasto"} aria-label="Detta il pasto" onClick=${voice.toggle}><${Icon} name="mic" /></button>
      <input type="file" ref=${fileRef} accept="audio/*" capture hidden onChange=${voice.onFile} />
      <button type="button" class="ib" data-tip="Fotografa il pasto" aria-label="Fotografa il pasto" disabled=${!enabled || photoBusy.value || a?.status === "running"}
        onClick=${() => photoRef.current?.click()}><${Icon} name="camera" /></button>
      <input type="file" ref=${photoRef} accept="image/*" hidden onChange=${(e) => { const f = e.target.files[0]; e.target.value = ""; if (f) describePhoto(f); }} />
      <button class="btn primary" disabled=${!enabled || a?.status === "running"}>Analizza</button></form>
    ${a && html`<div class="draft"><${Steps} steps=${a.steps} running=${a.status === "running"} />
      ${a.status === "done" && html`<${Draft} draft=${a.draft} />`}
      ${a.status === "error" && html`<div class="actions"><button class="btn sm" onClick=${() => (an.value = null)}>Chiudi</button></div>`}</div>`}
  </div>`;
}

function Draft({ draft }) {
  const ms = draft.meals.filter((m) => m.items.length);
  if (!ms.length) return html`<p class="note">Nessun alimento riconosciuto.</p><div class="actions"><button class="btn" onClick=${() => closeAnalysis()}>Chiudi</button></div>`;
  return html`${draft.meals.map((m, mi) => { const t = sumVals(m.items); return html`<div class="draft-meal" key=${mi}>
      <div class="draft-head">
        <select class="field" value=${m.meal_type} onChange=${(e) => editDraft((d) => { d.meals[mi].meal_type = e.target.value; })} aria-label="Tipo di pasto">${MEAL_TYPES.map((x) => html`<option value=${x}>${x}</option>`)}</select>
        <input class="field" type="datetime-local" value=${(m.eaten_at || "").slice(0, 16)} onChange=${(e) => e.target.value && editDraft((d) => { d.meals[mi].eaten_at = e.target.value; })} aria-label="Giorno e ora" required />
        <span class="mono muted">${n0(t.calories)} kcal</span>
        ${draft.meals.length > 1 && html`<span style="margin-left:auto"><${IconBtn} icon="x" kind="danger" tip="Togli questo pasto" onClick=${() => editDraft((d) => d.meals.splice(mi, 1))} /></span>`}
      </div>
      <${ItemsTable} items=${m.items} onChange=${(items) => editDraft((d) => { d.meals[mi].items = items; })} /></div>`; })}
    <p class="note">Tipo, giorno e ora li ha dedotti dal testo: correggili qui sopra prima di salvare.</p>
    <div class="actions"><button class="btn" onClick=${() => closeAnalysis()}>Annulla</button>
      <button class="btn primary" onClick=${saveDraft}>${ms.length > 1 ? `Salva ${ms.length} pasti` : "Salva pasto"}</button></div>`;
}

// ---------- day ----------
const dayMeals = () => (meals.value || []).filter((m) => mealDay(m) === day.value).sort((a, b) => a.local_time.localeCompare(b.local_time));

function QtyInput({ it }) {
  const set = (a) => { a = Math.max(0, Math.round(a * 10) / 10); patchItemLocal(it.id, (x) => setAmount(x, a)); saveItem(it, { amount: a }); };
  const step = it.unit === "pz" ? 0.5 : it.unit === "mg" ? 50 : it.amount >= 100 ? 10 : 5;
  const onKey = (e) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") { e.preventDefault(); set(it.amount + (e.key === "ArrowUp" ? 1 : -1) * step * (e.shiftKey ? 5 : 1)); }
    if (e.key === "Enter") e.target.blur();
  };
  return html`<span class="qty"><input inputmode="decimal" value=${n1(it.amount)} onKeyDown=${onKey}
    onChange=${(e) => set(Number(e.target.value.replace(",", ".")) || 0)} aria-label="Quantità di ${it.name}" /><span class="u">${it.unit}</span></span>`;
}
async function saveAs(m) {
  const def = `${cap(m.meal_type || "pasto")} del ${short(mealDay(m))}`;
  const name = await ask({ title: "Salva tra i miei pasti", text: "Lo ritrovi in I miei pasti, pronto da registrare con un tocco.", input: true, value: def, ok: "Salva" });
  if (name) { try { await send("POST", `/api/meals/${m.id}/save-as`, { name }); notify("Salvato tra i miei pasti"); } catch (e) { fail("Non salvato", e); } }
}
const MealTools = ({ m }) => html`<span class="tools">
  <${IconBtn} icon="star" tip="Salva tra i miei pasti" onClick=${() => saveAs(m)} />
  <${IconBtn} icon="edit" tip="Modifica pasto" onClick=${() => (mealEdit.value = m)} />
  <${IconBtn} icon="trash" kind="danger" tip="Elimina pasto" onClick=${() => removeMeal(m)} /></span>`;

// dragging a food onto another meal moves it there. The DOM is handled by Preact: SortableJS only does the gesture,
// then the row goes back where it was and the data changes.
function useMealDrag(ref, draggable, ms) {
  const sig = ms.map((m) => `${m.id}:${m.items.length}`).join(",");
  useEffect(() => {
    if (!ref.current || ms.length < 2) return;
    const list = [...ref.current.querySelectorAll("[data-meal]")].map((el) => Sortable.create(el, {
      group: "meal-items", sort: false, draggable, animation: 150, forceFallback: true, fallbackOnBody: true, fallbackTolerance: 4, delay: 250, delayOnTouchOnly: true,
      filter: "input, .x, .tools", preventOnFilter: false, ghostClass: "item-ghost", chosenClass: "item-chosen",
      onStart(e) { e.item._home = [e.from, e.item.nextSibling]; },
      onEnd(e) {
        const [home, next] = e.item._home, to = Number(e.to.dataset.meal);
        if (e.from === e.to) return;
        home.insertBefore(e.item, next);
        moveItem(Number(e.item.dataset.item), to);
      } }));
    return () => list.forEach((x) => x.destroy());
  }, [sig]);
}

function TableView({ ms, totals, g }) {
  const ref = useRef();
  useMealDrag(ref, "tr.item", ms);
  return html`<div class="scroll" ref=${ref}><table class="wide">
    <thead><tr><th>Alimento</th><th class="n">Quantità</th><th class="n">kcal</th><th class="n">P</th><th class="n">C</th><th class="n">G</th><th class="n">F</th><th></th></tr></thead>
    ${ms.map((m) => html`<tbody data-meal=${m.id} key=${m.id}>
      <tr class="group"><td><span class="t">${mealTime(m)}</span>${cap(m.meal_type || "pasto")}</td><td></td>${MACROS.map((k) => html`<td class="n">${fmtK(k, m.totals[k])}</td>`)}
        <td class="acts"><${MealTools} m=${m} /></td></tr>
      ${m.items.map((it) => html`<tr class="item" key=${it.id} data-item=${it.id}>
        <td class="name"><button class="plainbtn" onClick=${() => (editingItem.value = it.id)}>${it.name}</button>${it.kind === "supplement" ? html`<span class="tag">integr.</span>` : ""}${it.brand ? html` <span class="muted">· ${it.brand}</span>` : ""}${aiTag(it)}</td>
        <td class="n"><${QtyInput} it=${it} /></td>${MACROS.map((k) => html`<td class="n">${fmtK(k, itemVal(it, k))}</td>`)}
        <td><span class="x"><${IconBtn} icon="x" kind="danger" tip="Rimuovi" onClick=${() => removeItem(it)} /></span></td></tr>`)}</tbody>`)}
      <tbody><tr class="total"><td>Totale</td><td></td>${MACROS.map((k) => html`<td class="n ${totals[k] > g[k] && k !== "fiber" && k !== "protein" ? "over" : ""}">${fmtK(k, totals[k])}</td>`)}<td></td></tr>
      <tr class="goal"><td>Obiettivo${g.allDef ? " (predefinito)" : ""}</td><td></td>${MACROS.map((k) => html`<td class="n">${n0(g[k])}</td>`)}<td></td></tr>
    </tbody></table></div>
    <div class="hintline">Clic su una quantità per cambiarla · <span class="key">↑</span> <span class="key">↓</span> a passi, con <span class="key">⇧</span> più grandi · clic sul nome per nome, valori e altre azioni · trascina una riga su un altro pasto per spostarla · <span class="key">/</span> barra in alto</div>`;
}
function TimelineView({ ms }) {
  const ref = useRef();
  useMealDrag(ref, ".food", ms);
  // inside .scroll like the table: on a phone, if a meal is wider than the screen, it scrolls horizontally
  return html`<div class="scroll"><div class="timeline" ref=${ref}>${ms.map((m) => { const t = m.totals, kc = t.protein * 4 + t.carbs * 4 + t.fat * 9 || 1; return html`
    <div class="node" key=${m.id}><span class="time">${mealTime(m)}</span><div class="meal" data-meal=${m.id}>
      <div class="meal-head"><h3>${m.meal_type || "pasto"}</h3><span class="k"><b>${n0(t.calories)}</b> kcal</span><${MealTools} m=${m} /></div>
      ${m.raw_text && html`<div class="quote">«${m.raw_text}»</div>`}
      ${m.items.map((it) => html`<button class="food" key=${it.id} data-item=${it.id} onClick=${() => (editingItem.value = it.id)}>
        <span>${it.name}${it.kind === "supplement" ? html`<span class="tag">integr.</span>` : ""}${aiTag(it)}</span><span class="q">${qtyLabel(it)}</span>
        <span class="k">${it.kind === "supplement" ? "" : `${n0(itemVal(it, "calories"))} kcal`}</span></button>`)}
      <div class="mini" aria-hidden="true"><span style="flex-grow:${(t.protein * 4) / kc};background:var(--m-protein)"></span>
        <span style="flex-grow:${(t.carbs * 4) / kc};background:var(--m-carbs)"></span><span style="flex-grow:${(t.fat * 9) / kc};background:var(--m-fat)"></span></div>
    </div></div>`; })}</div></div>`;
}
const ViewSwitch = () => html`<div class="seg" role="group" aria-label="Vista">
  <button aria-pressed=${view.value === "timeline"} onClick=${() => { view.value = "timeline"; ls.set("foodView", "timeline"); }}><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="3" cy="3" r="2" fill="currentColor"/><circle cx="3" cy="11" r="2" fill="currentColor"/><path d="M3 3v8M7 3h6M7 11h6" stroke="currentColor" stroke-width="1.5"/></svg>Timeline</button>
  <button aria-pressed=${view.value === "table"} onClick=${() => { view.value = "table"; ls.set("foodView", "table"); }}><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M1 2.5h12M1 7h12M1 11.5h12M5 1v12" stroke="currentColor" stroke-width="1.5" fill="none"/></svg>Tabella</button></div>`;

function DayPanel() {
  const ms = dayMeals(), d = day.value, g = goals.value;
  const totals = sumVals(ms.flatMap((m) => m.items)), n = ms.reduce((s, m) => s + m.items.length, 0);
  return html`<${Panel} title=${html`${dayName(d)}${d >= addDays(todayKey(), -1) ? html` <small>${F.long.format(dateOf(d))}</small>` : ""}`}
      right=${html`<span class="right mono">${ms.length} ${ms.length === 1 ? "pasto" : "pasti"} · ${n} ${n === 1 ? "alimento" : "alimenti"}</span><${ViewSwitch} />`}>
    ${!ms.length ? html`<div class="empty">Nessun pasto registrato in questo giorno.<br />Scrivilo nella barra in alto o usa Aggiungi veloce.</div>`
      : view.value === "table" ? html`<${TableView} ms=${ms} totals=${totals} g=${g} />` : html`<${TimelineView} ms=${ms} />`}<//>`;
}
function DayCard() {
  const d = day.value, g = goals.value, t = sumVals(dayMeals().flatMap((m) => m.items)), left = g.calories - t.calories, today = todayKey();
  const word = d === today ? "oggi" : d === addDays(today, -1) ? "ieri" : `del ${short(d)}`;
  return html`<section class="panel">
    <div class="daynav"><button class="arrow" onClick=${() => (day.value = addDays(d, -1))} aria-label="Giorno prima" title="Giorno prima">‹</button>
      <span class="d">${dayName(d)}<small>${short(d)}</small></span>
      <button class="arrow" onClick=${() => (day.value = addDays(d, 1))} disabled=${d >= today} aria-label="Giorno dopo" title="Giorno dopo">›</button></div>
    <div class="ring-box"><${Ring} value=${t.calories} max=${g.calories} label=${n0(t.calories)} sub="/ ${n0(g.calories)} kcal" color=${t.calories > g.calories * 1.1 ? "var(--warn)" : "var(--accent)"} />
      <div class="big-side">Calorie di ${word}<b>${left >= 0 ? `−${n0(left)}` : `+${n0(-left)}`} kcal</b><span class="muted small">${left >= 0 ? "per arrivare all'obiettivo" : "oltre l'obiettivo"}</span></div></div>
    <div class="meters">${["protein", "carbs", "fat", "fiber"].map((k) => html`<${Meter} label=${LABEL[k]} value=${t[k]} max=${g[k]} color="var(--m-${k})" text=${html`<b>${n0(t[k])}</b> / ${n0(g[k])} g`} />`)}</div>
    <div class="foot"><span>${g.allDef ? `Obiettivi predefiniti · ${GOAL_TYPES[g.type] || g.type}` : `${GOAL_TYPES[g.type] || g.type} · ${MACROS.some((k) => g.isDef[k]) ? "obiettivi personali, gli altri della dieta sana" : "obiettivi personali"}`}</span>
      <button class="btn sm" onClick=${() => (goalsOpen.value = true)}>Modifica obiettivi</button></div></section>`;
}
function Quick() {
  const supps = supplements.value, fds = foods.value, d = day.value;
  const taken = new Map();
  for (const m of dayMeals()) for (const i of m.items) if (i.kind === "supplement") { const c = supps.find((s) => i.ref_id === `catalog:${s.id}` || s.name.toLowerCase() === i.name.toLowerCase()); if (c) taken.set(c.id, (taken.get(c.id) || 0) + 1); }
  const chips = (list, isSupp) => html`<div class="chips">
    ${list.slice(0, MAX_CHIPS).map((c) => { const k = isSupp ? taken.get(c.id) : 0; return html`<button class="chip ${k ? "taken" : ""}" onClick=${() => logCatalog(c, d)}
      title=${k ? "Già preso: registra un'altra dose" : `Registra ${c.name}`}>+ ${c.name}${c.default_amount ? html` <span class="d">${n1(c.default_amount)} ${c.default_unit}</span>` : ""}${k ? html`<span class="ok">✓${k > 1 ? k : ""}</span>` : ""}</button>`; })}
    ${list.length > MAX_CHIPS && html`<a class="chip all" href=${isSupp ? "#/food/saved/supplements" : "#/food/saved/foods"}>Tutti (${list.length}) →</a>`}
    ${!list.length && html`<span class="muted small">Ancora nessuno: aggiungili in <a href=${isSupp ? "#/food/saved/supplements" : "#/food/saved/foods"}>I miei pasti</a>.</span>`}</div>`;
  return html`<${Panel} title="Aggiungi veloce" right=${html`<span class="right">${d === todayKey() ? "" : `su ${dayName(d).toLowerCase()}`}</span>`}><div class="quick">
    <div><div class="lab-up">Integratori</div>${chips(supps, true)}</div><div><div class="lab-up">Alimenti</div>${chips(fds, false)}</div></div><//>`;
}

export function MealLog() {
  useEffect(() => { loadFood().catch((e) => fail("Pasti non caricati", e)); }, []);
  if (!meals.value) return html`<${PageHead} title="Pasti" tabs=${TABS} current="#/food" /><${Loading} />`;
  return html`<${PageHead} title="Pasti" tabs=${TABS} current="#/food" /><${Cmd} />
    <div class="cols"><div class="stack"><${DayPanel} /></div><aside class="side first"><${DayCard} /><${Quick} /></aside></div><${FoodOverlays} />`;
}
