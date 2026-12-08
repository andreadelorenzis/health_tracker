// Workout mode. The session lives here as a full document and at every change it is saved again (idempotent PUT),
// with a copy in the browser until the server confirms. Every 3 s the revision on the server is checked: if the watch
// saved something, the page updates by itself (if there are no pending changes here). It moves to the next exercise only with «Esercizio completato».
// Changes affect the session; the starting program changes only with «Salva programma».
import { html, signal, useState, useEffect, ls, cap, n0, dur, hmS, getJson, authFetch, send, notify, fail, ask, go, PageHead, Panel, Kv, Loading, Dialog, Icon, IconBtn } from "../lib.js";
import { kindLabel, SET_TYPES, kg, setTarget, uuid4, Thumb, Picker, pickExercise } from "./gym.js";

const BACKUP = "workoutBackup";
const wo = { s: null, cur: null, last: {}, bests: {}, lastDone: null, restAdj: 0, seq: 0, inflight: false, lastTry: 0, saving: Promise.resolve(), polling: false };
const rev = signal(0);               // grows at every change: the page redraws
const syncText = signal({ t: "salvato", err: false });
const open = signal(new Set());
const bump = () => { rev.value++; };
const curKey = () => `woCur:${wo.s.id}`, restKey = () => `woRest:${wo.s.id}`;
const readBackup = () => ls.json(BACKUP, null);
const writeBackup = (pending) => ls.set(BACKUP, JSON.stringify({ id: wo.s.id, s: wo.s, pending, at: new Date().toISOString() }));

function doc() {
  const s = wo.s;
  return { template_id: s.template_id, name: s.name, started_at: s.started_at, ended_at: s.ended_at || null, status: s.status, notes: s.notes || "", rpe: s.rpe ?? null, source: "web", cur_ex: wo.cur ?? -1, rev: s.rev ?? null,
    exercises: s.exercises.map((e) => ({ exercise_id: e.exercise_id, block_index: e.block_index, block_kind: e.block_kind, block_name: e.block_name || "", rest_s: e.rest_s ?? null, notes: e.notes || "", sets: e.sets })) };
}
// every change is saved right away, in order; a copy also stays in the browser
function save() {
  const d = doc(), id = wo.s.id, seq = ++wo.seq, base = d.rev;
  writeBackup(true);
  syncText.value = { t: "salvo…", err: false };
  wo.inflight = true; wo.lastTry = Date.now();
  wo.saving = wo.saving.catch(() => {}).then(() => authFetch(`/api/gym/sessions/${id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) }))
    .then((r) => r.json()).then((out) => {
      wo.inflight = false;
      if (wo.s?.id === id && out.rev != null) {
        // the watch had also saved in the meantime: the server merged the two versions, take its one
        if (seq === wo.seq && base != null && out.rev > base + 1 && out.status === "in_progress") applyServer(out);
        else if (out.rev > (wo.s.rev ?? -1)) wo.s.rev = out.rev;
      }
      if (seq === wo.seq && wo.s?.id === id) writeBackup(false);
      syncText.value = { t: "salvato", err: false }; return out;
    })
    .catch((e) => { wo.inflight = false; syncText.value = { t: "modifiche non ancora inviate · salvate nel telefono, riprovo", err: true }; throw e; });
  bump();
  return wo.saving;
}

// ----- structure: used to tell whether the workout changed compared to the program -----
const num = (v) => (v === undefined || v === null || v === "" ? null : Number(v));
function structure() {
  const out = []; let prev;
  for (const e of wo.s.exercises) {
    if (!out.length || e.block_index !== prev) { out.push({ kind: e.block_kind, name: e.block_name || "", ex: [] }); prev = e.block_index; }
    out[out.length - 1].ex.push({ id: e.exercise_id, sets: e.sets.filter((x) => e.block_kind !== "straight" || (x.round || 1) === 1).map((x) => [x.set_type || "normal", num(x.reps ?? x.target_reps), num(x.weight_kg ?? x.target_weight_kg), num(x.duration_s ?? x.target_duration_s)]) });
  }
  return JSON.stringify(out);
}
const tplSets = (b, e) => (b.kind && b.kind !== "straight" ? Array.from({ length: b.rounds || 1 }, () => e.sets).flat() : e.sets);
const tplStructure = (blocks) => JSON.stringify((blocks || []).map((b) => ({ kind: b.kind || "straight", name: b.name || "", ex: b.exercises.map((e) => ({ id: e.exercise_id, sets: tplSets(b, e).map((x) => [x.type || "normal", num(x.reps), num(x.weight_kg), num(x.duration_s)]) })) })));
const modified = () => (wo.s.template_id ? structure() !== tplStructure(wo.s.template_blocks) : wo.s.exercises.length > 0);

// ----- current exercise, rounds, blocks -----
function setCur(i) { wo.cur = i; wo.s.cur_ex = i ?? -1; ls.set(curKey(), String(i ?? -1)); }
// the current exercise is on the server too (cur_ex): if the workout moved on on the watch, it restarts from there
function initCur() {
  const ex = wo.s.exercises, first = ex.findIndex((e) => e.sets.some((x) => x.status === "planned"));
  const n = Number.isInteger(wo.s.cur_ex) ? wo.s.cur_ex : Number(ls.get(curKey(), "NaN"));
  wo.cur = n >= 0 && n < ex.length ? n : n === -1 && first < 0 ? null : first >= 0 ? first : null;
}
// circuit: the block's exercises alternate, one set each; round N is set N of each one
const circ = (e) => !!e && e.block_kind !== "straight";
const blockIdx = (bi) => wo.s.exercises.map((_, k) => k).filter((k) => wo.s.exercises[k].block_index === bi);
const hasPlanned = (e) => e.sets.some((x) => x.status === "planned");
// after a set it is the turn of the next exercise of the block, in rotation, that still has sets to do
function nextInCircuit(from) {
  const idx = blockIdx(wo.s.exercises[from].block_index), p = idx.indexOf(from);
  for (let k = 1; k <= idx.length; k++) { const i = idx[(p + k) % idx.length]; if (hasPlanned(wo.s.exercises[i])) return i; }
  return from;
}
// «live» exercises: the current one and, in a circuit, all the others of its block
const live = (i) => wo.cur != null && (i === wo.cur || (circ(wo.s.exercises[wo.cur]) && wo.s.exercises[i].block_index === wo.s.exercises[wo.cur].block_index));
function roundOf(idx) {
  const ex = wo.s.exercises, total = Math.max(0, ...idx.map((i) => ex[i].sets.length));
  const n = Math.min(...idx.map((i) => ex[i].sets.filter((x) => x.status !== "planned").length));
  return { n: Math.min(total, n + 1), total };
}
function blocks() { const out = []; wo.s.exercises.forEach((e, i) => { if (!out.length || out[out.length - 1].bi !== e.block_index) out.push({ bi: e.block_index, kind: e.block_kind, idx: [] }); out[out.length - 1].idx.push(i); }); return out; }
function renumber() { let n = -1, prev = NaN; for (const e of wo.s.exercises) { if (e.block_index !== prev) { n++; prev = e.block_index; } e.block_index = n; } }
const isTimed = (x) => x.target_duration_s != null && x.target_reps == null && x.reps == null;
const val = (x, k) => (x.status === "done" ? x[k] ?? x[`target_${k}`] : x[`target_${k}`]);
// value typed in the field: accepts the comma («7,5»); text that is not a number does not clear the value
function put(x, k, raw) {
  const t = String(raw ?? "").trim().replace(",", ".");
  const v = t === "" ? null : Number(t);
  if (Number.isNaN(v)) return;
  const out = v == null ? null : k === "weight_kg" ? Math.max(0, Math.round(v * 100) / 100) : Math.max(0, Math.round(v));
  x[`target_${k}`] = out;
  if (x.status === "done") x[k] = out;
}

// ----- rest: from the most recent completion; «−10 s» removes time if you forgot to complete -----
function initRest() {
  const done = wo.s.exercises.flatMap((e) => e.sets).filter((x) => x.status === "done" && x.completed_at).map((x) => x.completed_at);
  wo.lastDone = done.length ? done.reduce((a, b) => (new Date(a) > new Date(b) ? a : b)) : null;
  wo.restAdj = 0;
  const saved = ls.json(restKey(), null);
  if (saved && saved.since === wo.lastDone) wo.restAdj = saved.adj || 0;
}
const saveRest = () => ls.set(restKey(), JSON.stringify({ since: wo.lastDone, adj: wo.restAdj }));
const restRaw = () => (wo.lastDone ? Math.max(0, Math.round((Date.now() - new Date(wo.lastDone)) / 1000)) : 0);
const restNow = () => Math.max(0, restRaw() - wo.restAdj);

// ----- personal records: the same rules as _record_kinds in gym/service.py -----
const REC = { weight: "peso massimo", reps: "più ripetizioni", e1rm: "1RM stimato", volume: "volume della serie", duration: "durata" };
const e1rm = (w, r) => Math.round((r === 1 ? w : w * (1 + r / 30)) * 10) / 10;
function addBest(b, r, w, d) {
  b.n++;
  if (w && r) { b.weight = Math.max(b.weight, w); b.e1rm = Math.max(b.e1rm, e1rm(w, r)); b.volume = Math.max(b.volume, w * r); b.front.set(w, Math.max(b.front.get(w) || 0, r)); }
  else if (r) b.reps_bw = Math.max(b.reps_bw, r);
  if (d) b.duration = Math.max(b.duration, d);
}
function recordKinds(b, r, w, d) {
  const out = [];
  if (w && r) {
    if (!b.weight) return [];
    if (w > b.weight) out.push("weight");
    else if (r > Math.max(0, ...[...b.front].filter(([bw]) => bw >= w).map(([, br]) => br))) out.push("reps");
    if (e1rm(w, r) > b.e1rm) out.push("e1rm");
    if (w * r > b.volume) out.push("volume");
  } else if (r && !w) { if (b.reps_bw && r > b.reps_bw) out.push("reps"); }
  else if (d && b.duration && d > b.duration) out.push("duration");
  return out;
}
// records beaten by a set done: compared with the workouts before this one and the sets of the same exercise done earlier today
function setRecords(e, x) {
  const h = wo.bests[e.exercise_id];
  if (!h || !h.n || x.status !== "done" || x.set_type === "warmup") return [];
  const before = recordKinds({ ...h, front: new Map(h.front) }, x.reps, x.weight_kg, x.duration_s);
  if (!before.length) return [];
  const b = { ...h, front: new Map(h.front) };
  wo.s.exercises.filter((q) => q.exercise_id === e.exercise_id).flatMap((q) => q.sets)
    .filter((q) => q !== x && q.status === "done" && q.set_type !== "warmup" && q.completed_at && x.completed_at && q.completed_at < x.completed_at)
    .forEach((q) => addBest(b, q.reps, q.weight_kg, q.duration_s));
  return recordKinds(b, x.reps, x.weight_kg, x.duration_s).filter((k) => before.includes(k));
}
const setText = (x) => (x.weight_kg && x.reps ? `${x.reps} × ${x.weight_kg} kg` : x.reps ? `${x.reps} ripetizioni` : x.duration_s ? `${x.duration_s} s` : "");

function completeSet(e, x) {
  const now = new Date().toISOString();
  x.status = "done"; x.reps = x.target_reps ?? null; x.weight_kg = x.target_weight_kg ?? null;
  if (x.target_duration_s != null) x.duration_s = x.target_duration_s;
  x.started_at = x.started_at || wo.lastDone || wo.s.started_at;
  x.rest_taken_s = wo.lastDone ? restNow() : null;
  x.completed_at = now; wo.lastDone = now; wo.restAdj = 0; saveRest();
  const rk = setRecords(e, x);
  if (rk.length) notify(`🏆 Nuovo record: ${e.name} ${setText(x)} (${rk.map((k) => REC[k]).join(", ")})`);
  // circuit: it is the next exercise's turn, and the page scrolls to its set to do
  if (circ(e)) { setCur(nextInCircuit(wo.s.exercises.indexOf(e))); setTimeout(() => document.querySelector(".wo-ex.current .wo-set.active")?.scrollIntoView({ block: "center", behavior: "smooth" }), 80); }
}
function addSet(e) {
  const b = e.sets[e.sets.length - 1] || {};
  e.sets.push({ id: uuid4(), round: 1, set_type: "normal", status: "planned", target_reps: b.target_reps ?? (b.target_duration_s != null ? null : 10), target_weight_kg: b.target_weight_kg ?? null, target_duration_s: b.target_duration_s ?? null, rest_s: b.rest_s ?? null });
}
function completeExercise() {
  const ex = wo.s.exercises, e = ex[wo.cur];
  const idx = e.block_kind !== "straight" ? ex.map((_, i) => i).filter((i) => ex[i].block_index === e.block_index) : [wo.cur];
  idx.forEach((i) => ex[i].sets.forEach((x) => { if (x.status === "planned") x.status = "skipped"; }));       // the sets not done stay as skipped
  const last = Math.max(...idx), next = ex.findIndex((x, i) => i > last && x.sets.some((st) => st.status === "planned"));
  open.value = new Set(); setCur(next >= 0 ? next : null); save();
  setTimeout(() => document.querySelector(".wo-ex.current")?.scrollIntoView({ block: "start", behavior: "smooth" }), 50);
}
function newExercise(p, blockIndex, blockName) {
  const timed = p.category === "stretching";
  const item = { exercise_id: p.id, name: p.name, images: p.images, block_index: blockIndex, block_kind: "straight", block_name: blockName, rest_s: null, notes: "", sets: [] };
  for (let k = 0; k < (timed ? 2 : 3); k++) item.sets.push({ id: uuid4(), round: 1, set_type: "normal", status: "planned", target_reps: timed ? null : 10, target_weight_kg: null, target_duration_s: timed ? 30 : null });
  return item;
}
function removeExercises(indices) {
  const ex = wo.s.exercises, current = wo.cur != null ? ex[wo.cur] : null, first = Math.min(...indices);
  [...indices].sort((a, b) => b - a).forEach((k) => ex.splice(k, 1));
  renumber(); open.value = new Set();
  if (current && ex.includes(current)) setCur(ex.indexOf(current));
  else if (current) { const next = ex.findIndex((x, k) => k >= first && x.sets.some((st) => st.status === "planned")); setCur(next >= 0 ? next : null); }
  save();
}
// new exercise at the end of the current block (not added to blocks already done: for those there is «+ Blocco»)
async function addExercise() {
  const list = wo.s.exercises, cur = wo.cur != null ? list[wo.cur] : null;
  if (!cur) return;
  const p = await pickExercise(); if (!p) return;
  const item = Object.assign(newExercise(p, cur.block_index, cur.block_name || ""), { block_kind: cur.block_kind });
  list.splice(Math.max(...blockIdx(cur.block_index)) + 1, 0, item); renumber(); open.value = new Set();
  save();
}
// block type: classic sets or circuit
function setKind(bi, kind) {
  const ex = wo.s.exercises;
  blockIdx(bi).forEach((k) => { ex[k].block_kind = kind; ex[k].sets.forEach((st) => { st.round = 1; }); });
  if (kind !== "straight" && wo.cur != null && ex[wo.cur].block_index === bi && !hasPlanned(ex[wo.cur])) setCur(nextInCircuit(wo.cur));
  open.value = new Set(); save();
}
// new block after block `after` (−1 = at the top, null = at the bottom)
function insertBlock(picked, kind, after) {
  const ex = wo.s.exercises, current = wo.cur != null ? ex[wo.cur] : null;
  const at = after == null ? ex.length : after < 0 ? 0 : Math.max(...blockIdx(after)) + 1;
  const items = picked.map((p) => Object.assign(newExercise(p, -0.5, ""), { block_kind: kind }));
  ex.splice(at, 0, ...items); renumber(); open.value = new Set();
  setCur(current ? ex.indexOf(current) : at);
  save();
}
async function renameBlock(bi) {
  const items = wo.s.exercises.filter((x) => x.block_index === bi);
  const name = await ask({ title: "Nome del blocco", text: "Es. Riscaldamento, Petto, Stretching. Vuoto per il nome predefinito.", input: true, value: items[0]?.block_name || "", ok: "Salva" });
  if (name == null) return; items.forEach((x) => { x.block_name = name.trim().slice(0, 80); }); save();
}
async function removeBlock(bi) {
  const idx = wo.s.exercises.map((x, k) => (x.block_index === bi ? k : -1)).filter((k) => k >= 0), done = idx.some((k) => wo.s.exercises[k].sets.some((x) => x.status === "done"));
  if (await ask({ title: "Eliminare il blocco?", ok: "Elimina", danger: true, text: `${idx.length === 1 ? "L'esercizio esce" : `I ${idx.length} esercizi escono`} dall'allenamento di oggi${done ? ", comprese le serie già fatte" : ""}.` })) removeExercises(idx);
}
async function saveTemplate(name) {
  const s = wo.s;
  let body = { template_id: s.template_id };
  if (!s.template_id) {
    if (name === undefined) name = await ask({ title: "Salva come programma", text: "Dai un nome al programma: lo ritrovi in Programmi.", input: true, value: s.name === "Allenamento libero" ? "" : s.name, placeholder: "es. Gambe, Spinta A", ok: "Salva" });
    if (typeof name !== "string" || !name.trim()) return null;
    body = { name: name.trim() };
  }
  try {
    await wo.saving.catch(() => {});
    const out = await send("POST", `/api/gym/sessions/${s.id}/to-template`, body, { refresh: false });
    s.template_id = out.id; s.template_blocks = out.blocks; if (!body.template_id) s.name = out.name;
    bump(); notify(`Programma «${out.name}» salvato`);
    return out;
  } catch (e) { fail("Programma non salvato", e); return null; }
}

// ----- loading: the browser copy with changes not yet on the server is worth more than the server's -----
async function load() {
  let session = null, offline = null;
  try { ({ session } = await getJson("/api/gym/sessions/active")); } catch (e) { offline = e; }
  const bk = readBackup();
  const restore = bk && bk.pending && bk.s?.status === "in_progress" && (session ? session.id === bk.id : offline);
  if (restore) session = { ...(session || {}), ...bk.s, last: session?.last ?? bk.s.last, bests: session?.bests ?? bk.s.bests, template_blocks: session?.template_blocks ?? bk.s.template_blocks };
  if (!session) { if (offline) throw offline; wo.s = null; return false; }
  wo.s = session; wo.last = session.last || {}; wo.bests = session.bests || {}; open.value = new Set();
  initRest(); initCur(); bump();
  if (restore) { notify("Ripristinate le modifiche rimaste nel telefono"); save().catch(() => {}); }
  return true;
}

// ----- updates from the other device (watch) -----
// session from the server: replaces the open one, keeping the current exercise and the rest
function applyServer(session) {
  wo.s = { ...session, last: session.last || wo.s.last, template_blocks: session.template_blocks || wo.s.template_blocks };
  if (session.bests) wo.bests = session.bests;
  const n = session.cur_ex, len = wo.s.exercises.length;
  if (Number.isInteger(n)) setCur(n >= 0 && n < len ? n : null);
  else if (wo.cur != null && wo.cur >= len) setCur(null);
  initRest(); writeBackup(false); bump();
}
const typing = () => { const a = document.activeElement; return !!a?.closest?.(".wo") && a.matches("input, textarea, select"); };
async function poll() {
  if (!wo.s || wo.polling || wo.inflight || document.hidden || readBackup()?.pending || typing()) return;
  wo.polling = true;
  try {
    const { id, rev } = await getJson("/api/gym/sessions/active/rev"), mine = wo.s?.id, seq = wo.seq;
    if (!mine) return;
    if (id === mine) {
      if (rev <= (wo.s.rev ?? -1)) return;
      const { session } = await getJson("/api/gym/sessions/active");
      if (session?.id === wo.s?.id && seq === wo.seq && !wo.inflight && !typing()) applyServer(session);
      return;
    }
    // ended (or discarded) on the watch, or another one started
    ls.set(BACKUP, null); ls.set(curKey(), null); ls.set(restKey(), null);
    if (id) { await load(); return; }
    let old = null;
    try { old = await getJson(`/api/gym/sessions/${mine}`); } catch (_) {}
    wo.s = null; bump();
    if (old?.status === "completed") { notify("Allenamento terminato sull'altro dispositivo"); go(`#/gym/history/${mine}`); }
    else { notify("L'allenamento non è più in corso"); go("#/gym"); }
  } catch (_) { /* server unreachable: retry at the next round */ }
  finally { wo.polling = false; }
}

function useTick() {
  const [, t] = useState(0);
  useEffect(() => { let k = 0; const h = setInterval(() => {
    t((x) => x + 1);
    if (++k % 3 === 0) poll();
    // changes not yet on the server: retry every 20 s
    if (wo.s && !wo.inflight && Date.now() - wo.lastTry > 20000 && readBackup()?.pending) save().catch(() => {});
  }, 1000); return () => clearInterval(h); }, []);
}

// numeric field that keeps what is being typed: the page redraws every second (duration, rest) and a
// field bound to the saved value would jump back mid-typing. The value goes into the session when leaving the field.
function Num({ value, onCommit, ...p }) {
  const [draft, setDraft] = useState(null);
  const commit = (ev) => { if (draft === null) return; const v = ev.target.value; setDraft(null); if (v !== String(value ?? "")) onCommit(v); };
  return html`<input class="field" type="text" autocomplete="off" ...${p} value=${draft ?? value ?? ""} onInput=${(ev) => setDraft(ev.target.value)}
    onBlur=${commit} onKeyDown=${(ev) => { if (ev.key === "Enter") ev.target.blur(); }} />`;
}

function SetsGrid({ i, mode, hl }) {
  const e = wo.s.exercises[i], cur = mode === "active", editable = mode !== "ro";
  const first = cur ? e.sets.findIndex((x) => x.status === "planned") : -1, active = hl ? first : -1;
  const timed = e.sets.length > 0 && e.sets.every(isTimed), ref = e.sets[first] || e.sets[e.sets.length - 1] || {};
  const k1 = timed ? "duration_s" : "reps";
  let n = 0;
  return html`<div class="wo-sets">
    <div class="wo-set head"><span>#</span><span>${timed ? "Secondi" : "Ripetizioni"}</span><span>Kg</span><span></span><span></span></div>
    ${editable && e.sets.length > 1 && html`<div class="wo-set all"><span class="small muted">Tutte</span>
      <${Num} inputmode="numeric" placeholder=${val(ref, k1) ?? "–"} aria-label="${timed ? "Secondi" : "Ripetizioni"} per tutte le serie" onCommit=${(v) => { if (v === "") return; e.sets.filter((x) => x.status !== "skipped").forEach((x) => put(x, k1, v)); save(); }} />
      <${Num} inputmode="decimal" step="any" placeholder=${val(ref, "weight_kg") ?? "–"} aria-label="Kg per tutte le serie" onCommit=${(v) => { if (v === "") return; e.sets.filter((x) => x.status !== "skipped").forEach((x) => put(x, "weight_kg", v)); save(); }} />
      <span></span><span></span></div>`}
    ${e.sets.map((x, j) => { const st = x.status === "done" ? "done" : x.status === "skipped" ? "skipped" : j === active ? "active" : "next", k = isTimed(x) ? "duration_s" : "reps";
      return html`<div class="wo-set ${st}" key=${x.id || j}>
        <span class="mono" title=${SET_TYPES[x.set_type] || ""}>${x.set_type === "warmup" ? "R" : ++n}${(() => { const rk = setRecords(e, x); return rk.length ? html`<span class="wo-pr" title="Record: ${rk.map((k) => REC[k]).join(", ")}" aria-label="Record">🏆</span>` : ""; })()}</span>
        <${Num} inputmode="numeric" value=${val(x, k)} placeholder=${k === "duration_s" ? "sec" : "–"} disabled=${!editable} onCommit=${(v) => { put(x, k, v); save(); }} aria-label=${k === "duration_s" ? "Secondi" : "Ripetizioni"} />
        <${Num} inputmode="decimal" step="any" value=${val(x, "weight_kg")} placeholder="–" disabled=${!editable} onCommit=${(v) => { put(x, "weight_kg", v); save(); }} aria-label="Kg" />
        ${cur ? html`<button class="wo-check" disabled=${st === "skipped" || (x.status === "planned" && j !== first)} aria-label=${st === "done" ? "Riapri la serie" : "Completa la serie"} onClick=${() => {
            if (x.status === "done") { x.status = "planned"; x.completed_at = null; x.rest_taken_s = null; initRest(); } else completeSet(e, x); save(); }}><${Icon} name="check" size=${18} /></button>`
          : html`<span class="wo-check off">${st === "done" ? "✓" : st === "skipped" ? "–" : ""}</span>`}
        ${editable ? html`<${IconBtn} icon="x" kind="danger" tip="Elimina la serie" onClick=${() => { e.sets.splice(j, 1); save(); }} />` : html`<span></span>`}</div>`; })}
    ${!e.sets.length && html`<p class="note">Nessuna serie.</p>`}
  </div>`;
}

function Exercise({ i }) {
  const e = wo.s.exercises[i], cur = i === wo.cur, lv = live(i), op = lv || open.value.has(i);
  const nd = e.sets.filter((x) => x.status === "done").length, finished = e.sets.length > 0 && e.sets.every((x) => x.status !== "planned");
  const ref = e.sets.find((x) => x.status === "planned") || e.sets[e.sets.length - 1];
  const sub = lv ? `${nd} di ${e.sets.length} serie${wo.last[e.exercise_id] ? ` · l'ultima volta ${wo.last[e.exercise_id]}` : ""}` : finished ? `${nd} di ${e.sets.length} serie fatte` : e.sets.length ? `${e.sets.length} × ${setTarget(ref)}` : "nessuna serie";
  const toggle = () => { const o = new Set(open.value); o.has(i) ? o.delete(i) : o.add(i); open.value = o; };
  const swap = async () => { const p = await pickExercise(); if (p && p.id !== e.exercise_id) { Object.assign(e, { exercise_id: p.id, name: p.name, images: p.images }); save(); } };
  const rm = async () => { if (await ask({ title: "Rimuovere l'esercizio?", text: `${e.name} esce dall'allenamento di oggi.`, ok: "Rimuovi", danger: true })) removeExercises([i]); };
  return html`<div class="wo-ex ${cur ? "current" : finished ? "finished" : ""}">
    <button class="wo-ex-h" disabled=${lv} onClick=${toggle} aria-expanded=${op}><${Thumb} id=${e.exercise_id} images=${e.images} size=${40} />
      <span class="t"><b>${e.name}</b><small>${sub}</small></span><span class="state">${cur ? html`<span class="now">ora</span>` : finished ? "✓" : op ? "▴" : "▾"}</span></button>
    ${op && html`<div class="wo-ex-b"><${SetsGrid} i=${i} hl=${cur} mode=${lv ? "active" : "edit"} />
      ${!finished || lv ? html`<button class="linkbtn" onClick=${() => { addSet(e); save(); }}>+ Aggiungi serie</button>
        <div class="actions" style="justify-content:flex-start"><a class="btn sm" href="#/gym/exercises/${encodeURIComponent(e.exercise_id)}" target="_blank">Come si esegue ↗</a>
          <button class="btn sm" onClick=${swap}><${Icon} name="swap" size=${13} /> Cambia</button><button class="btn sm" onClick=${rm}>Rimuovi</button><span style="flex:1"></span>
          ${cur && html`<button class="btn primary" onClick=${completeExercise}><${Icon} name="check" size=${14} /> ${circ(e) ? "Circuito completato" : "Esercizio completato"}</button>`}</div>` : ""}</div>`}
  </div>`;
}

// new block: you pick the exercises (as many as you want) and the type, classic sets or circuit
const blockAt = signal(null);
function BlockDialog({ after, onClose }) {
  const [items, setItems] = useState([]), [kind, setKind] = useState("straight");
  const add = async () => { const p = await pickExercise(); if (p) setItems((l) => [...l, p]); };
  const ok = () => { if (!items.length) return; insertBlock(items, kind, after); onClose(); };
  return html`<${Dialog} title="Nuovo blocco" onClose=${onClose} onSubmit=${ok}>
    <label>Tipo<select class="field" value=${kind} onChange=${(ev) => setKind(ev.target.value)}><option value="straight">Serie classiche</option><option value="circuit">Circuito</option></select></label>
    <p class="note" style="margin:0">${kind === "circuit" ? "Gli esercizi si alternano, una serie a testa: il giro 1 è la prima serie di ognuno, e così via." : "Un esercizio alla volta: tutte le sue serie, poi il successivo."}</p>
    <div class="wo-pick">${items.map((p, k) => html`<div class="wo-pick-row" key=${k}><${Thumb} id=${p.id} images=${p.images} size=${34} /><b>${p.name}</b><span style="flex:1"></span>
      <${IconBtn} icon="x" kind="danger" tip="Togli" onClick=${() => setItems((l) => l.filter((_, j) => j !== k))} /></div>`)}
      ${!items.length && html`<p class="note">Nessun esercizio: aggiungine uno o più.</p>`}</div>
    <button type="button" class="btn" onClick=${add}><${Icon} name="plus" size=${14} /> Aggiungi esercizio</button>
    <div class="actions"><button type="button" class="btn" onClick=${onClose}>Annulla</button><button class="btn primary" disabled=${!items.length}>Aggiungi il blocco</button></div><//>`;
}

function FinishDialog({ onClose }) {
  const s = wo.s, planned = s.exercises.flatMap((x) => x.sets).filter((x) => x.status === "planned").length;
  const [rpe, setRpe] = useState(s.rpe ?? ""), [notes, setNotes] = useState(s.notes || "");
  const finish = async () => {
    s.rpe = rpe ? Math.min(10, Math.max(1, Number(rpe))) : null; s.notes = notes;
    const mod = modified();
    s.status = "completed"; s.ended_at = new Date().toISOString();
    onClose();
    let out;
    try { out = await save(); } catch (e) { s.status = "in_progress"; s.ended_at = null; bump(); fail("Non salvato", e); return; }
    ls.set(BACKUP, null); ls.set(curKey(), null); ls.set(restKey(), null);
    if (mod) {
      const answer = s.template_id ? await ask({ title: "Salvare le modifiche nel programma?", ok: "Salva", text: `Il programma «${s.name}» prende gli esercizi, le serie, le ripetizioni e i pesi di oggi.` })
        : await ask({ title: "Salvarlo come programma?", ok: "Salva", input: true, placeholder: "Nome, es. Gambe", text: "Questo allenamento libero diventa un programma da ripetere. Annulla per non salvarlo." });
      if (answer) await saveTemplate(s.template_id ? undefined : answer);
    }
    const rec = out.records || [];
    // straight to the summary, with a short notice instead of the dialog to confirm
    notify(`Allenamento salvato 💪 ${hmS(out.duration_s)} · ${out.sets_done} serie · ${n0(out.volume_kg)} kg${rec.length ? ` · nuovi record: ${rec.map((r) => `${r.name} ${r.set} (${REC[r.kind] || "record"})`).join(", ")}` : ""}`);
    wo.s = null; go(`#/gym/history/${out.id}`);
  };
  return html`<${Dialog} title="Termina l'allenamento" onClose=${onClose} onSubmit=${finish}>
    ${planned > 0 && html`<p class="note">Restano ${planned} serie non fatte: verranno salvate come non fatte.</p>`}
    <label>Fatica percepita (1-10)<input class="field" type="number" min="1" max="10" value=${rpe} onInput=${(e) => setRpe(e.target.value)} /></label>
    <label>Note<textarea class="field" rows="2" value=${notes} onInput=${(e) => setNotes(e.target.value)} placeholder="Es. spalla destra un po' rigida"></textarea></label>
    <div class="actions"><button type="button" class="btn" onClick=${onClose}>Continua</button><button class="btn primary">Termina</button></div><//>`;
}

export function Workout() {
  useTick();
  rev.value;
  const [state, setState] = useState("loading"), [fin, setFin] = useState(false);
  useEffect(() => { load().then((ok) => setState(ok ? "ok" : "none")).catch((e) => { setState("error"); fail("Allenamento non caricato", e); }); }, []);
  if (state === "loading") return html`<a class="back" href="#/gym">← Palestra</a><${Loading} />`;
  if (!wo.s || state !== "ok") return html`<a class="back" href="#/gym">← Palestra</a><div class="panel empty-big">Nessun allenamento in corso. <a href="#/gym">Iniziane uno</a>.</div>`;
  const s = wo.s, all = s.exercises.flatMap((e) => e.sets), done = all.filter((x) => x.status === "done");
  const volume = done.filter((x) => x.set_type !== "warmup").reduce((a, x) => a + (x.reps || 0) * (x.weight_kg || 0), 0), pct = all.length ? (done.length / all.length) * 100 : 0;
  const curEx = wo.cur != null ? s.exercises[wo.cur] : null, target = curEx?.rest_s, rest = restNow();
  const sync = syncText.value;
  return html`<div class="wo">
      ${wo.lastDone && wo.cur != null && html`<div class="rest ${target && rest >= target ? "over" : ""}"><${Icon} name="timer" size=${18} /><span>Recupero</span><b class="mono">${dur(rest)}</b>
      ${target && html`<span class="mono small">/ ${dur(target)}</span><div class="rest-track"><span style="width:${Math.min(100, (rest / target) * 100)}%"></span></div>`}
      <span style="flex:1"></span><button class="btn sm" onClick=${() => { wo.restAdj = Math.min(wo.restAdj + 10, restRaw()); saveRest(); bump(); }} title="Togli 10 secondi al recupero">−10 s</button></div>`}

      <div class="wo-hero"><div style="display:flex;justify-content:space-between;align-items:center"><a class="back" href="#/gym">← Palestra</a><span class="sync ${sync.err ? "err" : ""}" style="margin:0">${sync.t}</span></div>
        <h1>${s.name}</h1>
        <div class="wo-stats"><div><b class="mono">${dur((Date.now() - new Date(s.started_at)) / 1000)}</b><span>durata</span></div><div><b class="mono">${done.length}<small>/${all.length}</small></b><span>serie</span></div><div><b class="mono">${n0(volume)}<small> kg</small></b><span>volume</span></div></div>
        <div class="wo-progress"><span style="width:${pct}%"></span></div></div>
      ${!s.exercises.length && html`<div class="panel empty-big"><b>Allenamento libero</b><br />Aggiungi un blocco con gli esercizi che fai, man mano.<br /><button class="btn primary" style="margin-top:10px" onClick=${() => { blockAt.value = { after: null }; }}>+ Aggiungi blocco</button></div>`}
      ${blocks().map((b, bn) => { const first = s.exercises[b.idx[0]], active = b.idx.includes(wo.cur), finished = b.idx.every((i) => s.exercises[i].sets.length && s.exercises[i].sets.every((x) => x.status !== "planned"));
        const g = roundOf(b.idx), addAfter = active ? b.idx[b.idx.length - 1] : -1;
        return html`<section class="panel wo-block ${active ? "current" : ""} ${finished && !active ? "finished" : ""}" key=${b.bi}>
          <div class="panel-h"><span class="ttl">${first.block_name || `Blocco ${bn + 1}`}</span>${b.kind !== "straight" && html`<span class="tag acc">${kindLabel(b.kind)} · ${active ? `giro ${g.n} di ${g.total}` : `${g.total} giri`}</span>`}${finished && !active && html`<span class="tag">✓ fatto</span>`}
            <span style="flex:1"></span><select class="field sm wo-kind" aria-label="Tipo di blocco" value=${b.kind === "straight" ? "straight" : "circuit"} onChange=${(ev) => setKind(b.bi, ev.target.value)}><option value="straight">Serie classiche</option><option value="circuit">Circuito</option></select><${IconBtn} icon="edit" tip="Rinomina il blocco" onClick=${() => renameBlock(b.bi)} /><${IconBtn} icon="trash" kind="danger" tip="Elimina il blocco" onClick=${() => removeBlock(b.bi)} /></div>
          ${b.idx.map((i) => html`<${Exercise} i=${i} cur=${wo.cur} rev=${rev.value} key=${s.exercises[i].exercise_id + i} />${i === addAfter && html`<button class="linkbtn pad" onClick=${addExercise}>+ Aggiungi esercizio</button>`}`)}</section>
        ${bn < blocks().length - 1 && html`<button class="wo-add-between" onClick=${() => { blockAt.value = { after: b.bi }; }}>+ Blocco</button>`}`; })}
      ${s.exercises.length > 0 && wo.cur == null && html`<div class="panel empty-big"><b>Esercizi completati</b><br />Aggiungi un blocco o termina l'allenamento.</div>`}
      ${s.exercises.length > 0 && html`<button class="wo-add-block" onClick=${() => { blockAt.value = { after: null }; }}>+ Aggiungi blocco</button>`}
      <div class="wo-foot"><button class="btn" disabled=${!modified()} onClick=${() => saveTemplate()}>${s.template_id ? "Salva programma" : "Salva come programma"}</button>
        <button class="btn primary" onClick=${() => setFin(true)}>Termina</button></div>
    </div>
    ${fin && html`<${FinishDialog} onClose=${() => setFin(false)} />`}${blockAt.value && html`<${BlockDialog} after=${blockAt.value.after} onClose=${() => { blockAt.value = null; }} />`}<${Picker} />`;
}
