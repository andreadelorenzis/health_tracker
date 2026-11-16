"use strict";
// ---------- modalità allenamento ----------
// La sessione vive qui come documento completo e a ogni modifica viene risalvata (PUT idempotente).
// Ogni blocco è una card; l'esercizio corrente è aperto e modificabile, gli altri si aprono solo in lettura.
// Si passa all'esercizio successivo solo con «Esercizio completato».
// Le modifiche cambiano la sessione; il programma di partenza cambia solo con «Salva programma».

const wo = { s: null, cur: null, open: new Set(), saving: Promise.resolve(), last: {}, lastDone: null,
  restAdj: 0, seq: 0, inflight: false, lastTry: 0 };
// copia locale della sessione: {id, s, pending, at}. pending = modifiche che il server non ha ancora confermato
const WO_BACKUP = "workoutBackup";
const woCurKey = () => `woCur:${wo.s.id}`;
const woRestKey = () => `woRest:${wo.s.id}`;

function woReadBackup() {
  try { return JSON.parse(localStorage.getItem(WO_BACKUP) || "null"); } catch (_) { return null; }
}
function woWriteBackup(pending) {
  try { localStorage.setItem(WO_BACKUP, JSON.stringify({ id: wo.s.id, s: wo.s, pending, at: new Date().toISOString() })); } catch (_) {}
}

function woDoc() {
  const s = wo.s;
  return {
    template_id: s.template_id, name: s.name, started_at: s.started_at, ended_at: s.ended_at || null, status: s.status,
    notes: s.notes || "", rpe: s.rpe ?? null, source: "web",
    exercises: s.exercises.map((e) => ({ exercise_id: e.exercise_id, block_index: e.block_index, block_kind: e.block_kind,
      block_name: e.block_name || "", rest_s: e.rest_s ?? null, notes: e.notes || "", sets: e.sets })),
  };
}

// ogni modifica viene salvata subito, in ordine; una copia resta anche nel browser
function woSave() {
  const doc = woDoc(), id = wo.s.id, seq = ++wo.seq;
  woWriteBackup(true);
  const sync = (t, err = false) => {
    const el = document.getElementById("wo-sync");
    if (el) { el.textContent = t; el.classList.toggle("err", err); }
  };
  sync("salvo…");
  wo.inflight = true;
  wo.lastTry = Date.now();
  wo.saving = wo.saving.catch(() => {}).then(() => sendJson("PUT", `/api/gym/sessions/${id}`, doc)).then((r) => r.json()).then((out) => {
    wo.inflight = false;
    if (seq === wo.seq && wo.s?.id === id) woWriteBackup(false);     // il server ha l'ultima versione
    sync("salvato");
    return out;
  }).catch((e) => {
    wo.inflight = false;
    sync("modifiche non ancora inviate · salvate nel telefono, riprovo", true);
    throw e;
  });
  woMeta();
  return wo.saving;
}

// ----- struttura: serve a capire se l'allenamento è cambiato rispetto al programma -----
const woNum = (v) => (v === undefined || v === null || v === "" ? null : Number(v));
function woStructure() {
  const out = [];
  let prev;
  for (const e of wo.s.exercises) {
    if (!out.length || e.block_index !== prev) { out.push({ kind: e.block_kind, name: e.block_name || "", ex: [] }); prev = e.block_index; }
    out.at(-1).ex.push({ id: e.exercise_id, sets: e.sets.filter((x) => (x.round || 1) === 1).map((x) => [x.set_type || "normal",
      woNum(x.reps ?? x.target_reps), woNum(x.weight_kg ?? x.target_weight_kg), woNum(x.duration_s ?? x.target_duration_s)]) });
  }
  return JSON.stringify(out);
}
function woTemplateStructure(blocks) {
  return JSON.stringify((blocks || []).map((b) => ({ kind: b.kind || "straight", name: b.name || "", ex: b.exercises.map((e) => ({ id: e.exercise_id,
    sets: e.sets.map((x) => [x.type || "normal", woNum(x.reps), woNum(x.weight_kg), woNum(x.duration_s)]) })) })));
}
const woModified = () => (wo.s.template_id ? woStructure() !== woTemplateStructure(wo.s.template_blocks) : wo.s.exercises.length > 0);

// ----- esercizio corrente -----
function woSetCur(i) {
  wo.cur = i;
  try { localStorage.setItem(woCurKey(), String(i ?? -1)); } catch (_) {}
}
function woInitCur() {
  const ex = wo.s.exercises, firstPlanned = ex.findIndex((e) => e.sets.some((x) => x.status === "planned"));
  let saved = null;
  try { saved = localStorage.getItem(woCurKey()); } catch (_) {}
  const n = saved == null ? NaN : Number(saved);
  if (n >= 0 && n < ex.length) wo.cur = n;
  else if (n === -1 && firstPlanned < 0) wo.cur = null;
  else wo.cur = firstPlanned >= 0 ? firstPlanned : null;
}

// ordine delle serie nei blocchi a giri (superserie, circuiti): si alternano gli esercizi del blocco
function woQueue() {
  const q = [], ex = wo.s.exercises;
  for (const b of [...new Set(ex.map((e) => e.block_index))]) {
    const idx = ex.map((e, i) => i).filter((i) => ex[i].block_index === b);
    const rounds = Math.max(1, ...idx.flatMap((i) => ex[i].sets.map((s) => s.round || 1)));
    for (let r = 1; r <= rounds; r++) idx.forEach((i) => ex[i].sets.forEach((s, j) => { if ((s.round || 1) === r) q.push([i, j]); }));
  }
  return q;
}

function woBlocks() {
  const out = [];
  wo.s.exercises.forEach((e, i) => {
    if (!out.length || out.at(-1).bi !== e.block_index) out.push({ bi: e.block_index, kind: e.block_kind, idx: [] });
    out.at(-1).idx.push(i);
  });
  return out;
}
// dopo un inserimento: blocchi numerati di nuovo 0, 1, 2… nell'ordine in cui compaiono
function woRenumber() {
  let n = -1, prev = NaN;
  for (const e of wo.s.exercises) {
    if (e.block_index !== prev) { n++; prev = e.block_index; }
    e.block_index = n;
  }
}

// ----- valori delle serie: la riga modifica l'obiettivo, e anche il fatto se la serie è già completata -----
const woIsTimed = (x) => x.target_duration_s != null && x.target_reps == null && x.reps == null;
const woVal = (x, k) => (x.status === "done" ? x[k] ?? x[`target_${k}`] : x[`target_${k}`]);
function woPut(x, k, raw) {
  const v = raw === "" || raw == null ? null : Number(raw);
  const val = v == null || Number.isNaN(v) ? null : k === "weight_kg" ? Math.max(0, Math.round(v * 100) / 100) : Math.max(0, Math.round(v));
  x[`target_${k}`] = val;
  if (x.status === "done") x[k] = val;
}
const woMove = (arr, from, to) => arr.splice(to, 0, arr.splice(from, 1)[0]);

async function viewWorkout() {
  let session = null, offline = null;
  try { ({ session } = await api("/api/gym/sessions/active")); } catch (e) { offline = e; }
  // la copia nel telefono ha modifiche che il server non ha ricevuto (crash del browser, Wi-Fi assente): vale quella
  const bk = woReadBackup();
  const restore = bk && bk.pending && bk.s?.status === "in_progress" && (session ? session.id === bk.id : offline);
  if (restore) session = { ...(session || {}), ...bk.s, last: session?.last ?? bk.s.last, template_blocks: session?.template_blocks ?? bk.s.template_blocks };
  if (!session) {
    if (offline) throw offline;
    $view.innerHTML = `<a class="back" href="#/gym">← Palestra</a><div class="card empty">Nessun allenamento in corso. <a href="#/gym">Iniziane uno</a>.</div>`;
    return;
  }
  wo.s = session;
  wo.last = session.last || {};
  wo.open = new Set();
  woInitRest();
  woInitCur();
  woRender();
  woTick();
  if (restore) {
    toast("Ripristinate le modifiche rimaste nel telefono");
    woSave().catch(() => {});
  }
}

// ----- cronometro del recupero: dal completamento più recente; «−10 s» toglie tempo se si è dimenticato «Completa» -----
function woInitRest() {
  const done = wo.s.exercises.flatMap((e) => e.sets).filter((x) => x.status === "done" && x.completed_at).map((x) => x.completed_at);
  wo.lastDone = done.length ? done.reduce((a, b) => (new Date(a) > new Date(b) ? a : b)) : null;
  wo.restAdj = 0;
  try {
    const saved = JSON.parse(localStorage.getItem(woRestKey()) || "null");
    if (saved && saved.since === wo.lastDone) wo.restAdj = saved.adj || 0;
  } catch (_) {}
}
function woSaveRest() {
  try { localStorage.setItem(woRestKey(), JSON.stringify({ since: wo.lastDone, adj: wo.restAdj })); } catch (_) {}
}
const woRestRaw = () => (wo.lastDone ? Math.max(0, Math.round((Date.now() - new Date(wo.lastDone)) / 1000)) : 0);
const woRest = () => Math.max(0, woRestRaw() - wo.restAdj);
const woRestShown = () => wo.lastDone != null && wo.cur != null;
function woRestUpdate() {
  const $t = document.getElementById("wo-rest-t");
  if ($t) $t.textContent = dur(woRest());
}

function woRender() {
  const s = wo.s, ex = s.exercises;
  const all = ex.flatMap((e) => e.sets), done = all.filter((x) => x.status === "done");
  const volume = done.filter((x) => x.set_type !== "warmup").reduce((a, x) => a + (x.reps || 0) * (x.weight_kg || 0), 0);
  const pct = all.length ? Math.round((done.length / all.length) * 100) : 0;
  const elapsed = Math.round((Date.now() - new Date(s.started_at)) / 1000);

  $view.innerHTML = `<div class="wo">
    <div class="wo-rest" id="wo-rest"${woRestShown() ? "" : " hidden"}>
      <span>Recupero</span><b id="wo-rest-t">${dur(woRest())}</b>
      <button class="btn small" id="wo-rest-minus" title="Togli 10 secondi al recupero" aria-label="Togli 10 secondi al recupero">−10 s</button>
    </div>
    <div class="wo-hero">
      <div class="wo-hero-top"><a class="back" href="#/gym">← Palestra</a><span class="wo-sync" id="wo-sync">salvato</span></div>
      <h1>${esc(s.name)}</h1>
      <div class="wo-stats">
        <div><b id="wo-clock">${dur(elapsed)}</b><span>durata</span></div>
        <div><b>${done.length}<small>/${all.length}</small></b><span>serie</span></div>
        <div><b>${n0(volume)}<small> kg</small></b><span>volume</span></div>
      </div>
      <div class="wo-progress" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>
    </div>
    ${ex.length ? woBlocks().map(woBlockHtml).join("") : `<div class="card wo-empty">
      <div class="wo-empty-icon">🏋️</div><h2>Allenamento libero</h2>
      <p class="muted">Aggiungi gli esercizi man mano che li fai.</p>
      <button class="btn primary big" data-add-ex>＋ Aggiungi esercizio</button></div>`}
    ${ex.length ? `<button class="wo-add-block" data-add-block>＋ Aggiungi blocco</button>` : ""}
    ${ex.length && wo.cur == null ? `<div class="card wo-empty"><div class="wo-empty-icon">💪</div><h2>Esercizi completati</h2>
      <p class="muted">Aggiungi un altro esercizio o termina l'allenamento.</p>
      <button class="btn" data-add-ex>＋ Aggiungi esercizio</button></div>` : ""}
    <div class="wo-footer">
      <button class="btn" id="wo-save-tpl" disabled>${s.template_id ? "Salva programma" : "Salva come programma"}</button>
      <button class="btn primary" id="wo-finish">Termina</button>
    </div>
  </div>`;
  woBind();
  woMeta();
  // il cronometro del recupero resta subito sotto la barra in alto, che è anch'essa fissa
  const bar = document.querySelector("body > header");
  if (bar) document.documentElement.style.setProperty("--top-bar", `${bar.offsetHeight}px`);
}

function woBlockHtml(b, n) {
  const ex = wo.s.exercises;
  const active = b.idx.includes(wo.cur);
  const finished = b.idx.every((i) => ex[i].sets.length && ex[i].sets.every((x) => x.status !== "planned"));
  const rounds = Math.max(1, ...b.idx.flatMap((i) => ex[i].sets.map((x) => x.round || 1)));
  return `<section class="card wo-block${active ? " active" : ""}${finished && !active ? " finished" : ""}">
    <div class="wo-block-head"><span class="wo-block-name">${esc(ex[b.idx[0]].block_name || `Blocco ${n + 1}`)}</span>
      ${b.kind !== "straight" ? `<span class="tag">${BLOCK_KINDS[b.kind]}${rounds > 1 ? ` · ${rounds} giri` : ""}</span>` : ""}
      ${finished && !active ? `<span class="wo-block-done">✓ fatto</span>` : ""}
      <span class="spacer"></span>
      <button class="wo-icon" data-rename-block="${b.bi}" title="Rinomina il blocco" aria-label="Rinomina il blocco">✎</button>
      <button class="wo-icon" data-rm-block="${b.bi}" title="Elimina il blocco" aria-label="Elimina il blocco">✕</button></div>
    ${b.idx.map((i) => woExHtml(i) + (i === wo.cur ? `<button class="wo-add-ex" data-add-ex>＋ Aggiungi esercizio</button>` : "")).join("")}
  </section>`;
}

function woExHtml(i) {
  const e = wo.s.exercises[i], cur = i === wo.cur, open = cur || wo.open.has(i);
  const sets = e.sets, nDone = sets.filter((x) => x.status === "done").length;
  const finished = sets.length > 0 && sets.every((x) => x.status !== "planned");
  const ref = sets.find((x) => x.status === "planned") || sets.at(-1);
  const sub = cur ? `${nDone} di ${sets.length} serie${wo.last[e.exercise_id] ? ` · l'ultima volta ${esc(wo.last[e.exercise_id])}` : ""}`
    : finished ? `${nDone} di ${sets.length} serie fatte` : sets.length ? `${sets.length} × ${esc(setTarget(ref))}` : "nessuna serie";
  const mode = cur ? "active" : finished ? "ro" : "edit";
  return `<div class="wo-ex ${cur ? "current" : finished ? "finished" : "upcoming"}${open ? " open" : ""}" data-ex="${i}">
    <button class="wo-ex-head" ${cur ? "disabled" : `data-toggle="${i}"`} aria-expanded="${open}">
      ${e.images ? `<img src="${exImg(e.exercise_id)}" alt="" loading="lazy">` : `<span class="wo-ex-noimg">🏋️</span>`}
      <span class="wo-ex-title"><b>${esc(e.name)}</b><small>${sub}</small></span>
      <span class="wo-ex-state">${cur ? `<span class="wo-now">ora</span>` : finished ? "✓" : open ? "▴" : "▾"}</span>
    </button>
    ${open ? woSetsHtml(i, mode) : ""}
  </div>`;
}

function woSetsHtml(i, mode) {
  const e = wo.s.exercises[i];
  const cur = mode === "active", editable = mode !== "ro";
  const active = cur ? e.sets.findIndex((x) => x.status === "planned") : -1;
  const ro = editable ? "" : " disabled";
  const timed = e.sets.length > 0 && e.sets.every(woIsTimed);
  const ref = e.sets[active] || e.sets.at(-1) || {};
  let n = 0;
  return `<div class="wo-ex-body">
    <div class="wo-sets" data-sets="${i}">
      <div class="wo-set wo-set-head"><span></span><span>#</span><span>${timed ? "Secondi" : "Ripetizioni"}</span><span>Kg</span><span></span><span></span></div>
      ${editable && e.sets.length > 1 ? `<div class="wo-set wo-set-all"><span></span><span>Tutte</span>
        <input class="field" type="number" inputmode="numeric" min="0" data-all="${timed ? "duration_s" : "reps"}" placeholder="${woVal(ref, timed ? "duration_s" : "reps") ?? "–"}" aria-label="${timed ? "Secondi" : "Ripetizioni"} per tutte le serie da fare">
        <input class="field" type="number" inputmode="decimal" step="any" min="0" data-all="weight_kg" placeholder="${woVal(ref, "weight_kg") ?? "–"}" aria-label="Kg per tutte le serie da fare">
        <span></span><span></span></div>` : ""}
      ${e.sets.map((x, j) => {
        const state = x.status === "done" ? "done" : x.status === "skipped" ? "skipped" : j === active ? "active" : "next";
        const k = woIsTimed(x) ? "duration_s" : "reps";
        const label = x.set_type === "warmup" ? "R" : String(++n);
        return `<div class="wo-set ${state}" data-row="${j}">
          ${editable ? `<span class="wo-drag" data-drag="set" title="Trascina per riordinare">⠿</span>` : "<span></span>"}
          <span class="wo-set-n" title="${SET_TYPES[x.set_type] || ""}">${label}</span>
          <input class="field" type="number" inputmode="numeric" min="0" data-k="${k}" value="${woVal(x, k) ?? ""}" placeholder="${k === "duration_s" ? "sec" : "–"}" aria-label="${k === "duration_s" ? "Secondi" : "Ripetizioni"}"${ro}>
          <input class="field" type="number" inputmode="decimal" step="any" min="0" data-k="weight_kg" value="${woVal(x, "weight_kg") ?? ""}" placeholder="–" aria-label="Kg"${ro}>
          ${cur ? `<button class="wo-check" data-check="${j}" ${state === "active" || state === "done" ? "" : "disabled"} aria-label="${state === "done" ? "Riapri la serie" : "Completa la serie"}">✓</button>`
            : `<span class="wo-check-off">${state === "done" ? "✓" : ""}</span>`}
          ${editable ? `<button class="wo-del" data-del="${j}" aria-label="Elimina la serie" title="Elimina la serie">✕</button>` : "<span></span>"}
        </div>`;
      }).join("") || `<p class="muted wo-nosets">Nessuna serie.</p>`}
    </div>
    ${editable ? `<button class="wo-add-set" data-add-set>＋ Aggiungi serie</button>
      <div class="wo-ex-actions">
        <a class="btn ghost small" href="#/gym/exercises/${encodeURIComponent(e.exercise_id)}" target="_blank">Come si esegue ↗</a>
        <button class="btn ghost small" data-swap-ex title="Scegli un altro esercizio, tenendo le serie">✎ Cambia</button>
        <button class="btn ghost small" data-rm-ex>Rimuovi</button>
        <span class="spacer"></span>
        ${cur ? `<button class="btn primary" data-complete-ex>✓ ${e.block_kind !== "straight" ? "Blocco completato" : "Esercizio completato"}</button>` : ""}
      </div>` : ""}
  </div>`;
}

// aggiorna quello che cambia senza ridisegnare (i campi restano a fuoco)
function woMeta() {
  const b = document.getElementById("wo-save-tpl");
  if (b) b.disabled = !woModified();
}

function woBind() {
  const ex = wo.s.exercises;
  const on = (sel, fn) => $view.querySelectorAll(sel).forEach((el) => el.addEventListener("click", () => fn(el)));
  on("[data-toggle]", (el) => {
    const i = Number(el.dataset.toggle);
    if (wo.open.has(i)) wo.open.delete(i); else wo.open.add(i);
    woRender();
  });
  on("[data-add-ex]", woAddExercise);
  on("[data-add-block]", woAddBlock);
  on("[data-rename-block]", (el) => woRenameBlock(Number(el.dataset.renameBlock)));
  on("[data-rm-block]", (el) => woRemoveBlock(Number(el.dataset.rmBlock)));

  $view.querySelectorAll(".wo-ex[data-ex]").forEach((card) => {
    const i = Number(card.dataset.ex), e = ex[i];
    const box = card.querySelector("[data-sets]");
    if (!box || box.querySelector("input:disabled")) return;              // chiuso o in sola lettura
    const within = (sel, fn) => card.querySelectorAll(sel).forEach((el) => el.addEventListener("click", () => fn(el)));
    const rowSet = (el) => e.sets[Number(el.closest("[data-row]").dataset.row)];
    box.querySelectorAll("[data-row] input").forEach((inp) => inp.addEventListener("change", () => {
      woPut(rowSet(inp), inp.dataset.k, inp.value);
      woSave();
    }));
    box.querySelectorAll("[data-all]").forEach((inp) => inp.addEventListener("change", () => {
      if (inp.value === "") return;
      e.sets.filter((x) => x.status === "planned").forEach((x) => woPut(x, inp.dataset.all, inp.value));
      woSave(); woRender();
    }));
    within("[data-check]", (el) => {
      const x = e.sets[Number(el.dataset.check)];
      if (x.status === "done") {
        x.status = "planned"; x.completed_at = null; x.rest_taken_s = null;
        woInitRest();
      } else {
        el.closest("[data-row]").querySelectorAll("input").forEach((inp) => woPut(x, inp.dataset.k, inp.value));
        woCompleteSet(e, x);
      }
      woSave(); woRender();
    });
    within("[data-del]", (el) => { e.sets.splice(Number(el.dataset.del), 1); woSave(); woRender(); });
    within("[data-add-set]", () => { woAddSet(e); woSave(); woRender(); });
    within("[data-complete-ex]", woCompleteExercise);
    within("[data-swap-ex]", async () => {
      const picked = await pickExercise();
      if (!picked || picked.id === e.exercise_id) return;
      Object.assign(e, { exercise_id: picked.id, name: picked.name, images: picked.images });
      woSave(); woRender();
    });
    within("[data-rm-ex]", async () => {
      if (!(await modal({ title: "Rimuovere l'esercizio?", html: `${esc(e.name)} esce dall'allenamento di oggi.`, ok: "Rimuovi" }))) return;
      woRemoveExercises([i]);
    });
    makeSortable(box, { item: "[data-row]", handle: '[data-drag="set"]', onEnd: (from, to) => { woMove(e.sets, from, to); woSave(); woRender(); } });
  });

  document.getElementById("wo-save-tpl").addEventListener("click", async () => {
    const out = await woSaveTemplate();
    if (out) { woRender(); toast(`Programma «${out.name}» salvato`); }
  });
  document.getElementById("wo-finish").addEventListener("click", woFinish);
  document.getElementById("wo-rest-minus").addEventListener("click", () => {
    wo.restAdj = Math.min(wo.restAdj + 10, woRestRaw());
    woSaveRest();
    woRestUpdate();
  });
}

// toglie degli esercizi e tiene come corrente lo stesso esercizio (o il primo ancora da fare dopo)
function woRemoveExercises(indices) {
  const ex = wo.s.exercises;
  const current = wo.cur != null ? ex[wo.cur] : null;
  const first = Math.min(...indices);
  [...indices].sort((a, b) => b - a).forEach((k) => ex.splice(k, 1));
  woRenumber();
  wo.open.clear();
  if (current && ex.includes(current)) woSetCur(ex.indexOf(current));
  else if (current) {
    const next = ex.findIndex((x, k) => k >= first && x.sets.some((st) => st.status === "planned"));
    woSetCur(next >= 0 ? next : null);
  }
  woSave(); woRender();
}

async function woRenameBlock(bi) {
  const items = wo.s.exercises.filter((x) => x.block_index === bi);
  const name = await modal({ title: "Nome del blocco", html: "Es. Riscaldamento, Petto, Stretching. Vuoto per il nome predefinito.",
    input: true, type: "text", value: items[0]?.block_name || "", ok: "Salva" });
  if (typeof name !== "string") return;
  items.forEach((x) => { x.block_name = name.trim().slice(0, 80); });
  woSave(); woRender();
}

async function woRemoveBlock(bi) {
  const idx = wo.s.exercises.map((x, k) => (x.block_index === bi ? k : -1)).filter((k) => k >= 0);
  const done = idx.some((k) => wo.s.exercises[k].sets.some((x) => x.status === "done"));
  if (!(await modal({ title: "Eliminare il blocco?", ok: "Elimina",
    html: `${idx.length === 1 ? "L'esercizio esce" : `I ${idx.length} esercizi escono`} dall'allenamento di oggi${done ? ", comprese le serie già fatte" : ""}.` }))) return;
  woRemoveExercises(idx);
}

// blocco nuovo in fondo, con il primo esercizio
async function woAddBlock() {
  const picked = await pickExercise();
  if (!picked) return;
  const list = wo.s.exercises;
  list.push(woNewExercise(picked, Infinity, ""));
  woRenumber();
  if (wo.cur == null) woSetCur(list.length - 1);
  woSave(); woRender();
  document.querySelector(".wo-block:last-of-type")?.scrollIntoView({ block: "start", behavior: "smooth" });
}

function woNewExercise(picked, blockIndex, blockName) {
  const timed = picked.category === "stretching";
  const item = { exercise_id: picked.id, name: picked.name, images: picked.images, block_index: blockIndex, block_kind: "straight",
    block_name: blockName, rest_s: null, notes: "", sets: [] };
  for (let k = 0; k < (timed ? 2 : 3); k++) {
    item.sets.push({ id: uuid4(), round: 1, set_type: "normal", status: "planned",
      target_reps: timed ? null : 10, target_weight_kg: null, target_duration_s: timed ? 30 : null });
  }
  return item;
}

function woScrollToCurrent() {
  document.querySelector(".wo-ex.current")?.scrollIntoView({ block: "start", behavior: "smooth" });
}

function woCompleteSet(e, x) {
  const now = new Date().toISOString();
  x.status = "done";
  x.reps = x.target_reps ?? null;
  x.weight_kg = x.target_weight_kg ?? null;
  if (x.target_duration_s != null) x.duration_s = x.target_duration_s;
  x.started_at = x.started_at || wo.lastDone || wo.s.started_at;
  x.rest_taken_s = wo.lastDone ? woRest() : null;     // dal completamento precedente, meno i «−10 s»
  x.completed_at = now;
  wo.lastDone = now;
  wo.restAdj = 0;
  woSaveRest();
  // blocchi a giri: dopo una serie si passa all'esercizio successivo del blocco
  if (e.block_kind !== "straight") {
    const next = woQueue().find(([i, j]) => wo.s.exercises[i].block_index === e.block_index && wo.s.exercises[i].sets[j].status === "planned");
    if (next) woSetCur(next[0]);
  }
}

function woAddSet(e) {
  const base = e.sets.at(-1) || {};
  e.sets.push({ id: uuid4(), round: base.round || 1, set_type: "normal", status: "planned",
    target_reps: base.target_reps ?? (base.target_duration_s != null ? null : 10), target_weight_kg: base.target_weight_kg ?? null,
    target_duration_s: base.target_duration_s ?? null, rest_s: base.rest_s ?? null });
}

function woCompleteExercise() {
  const ex = wo.s.exercises, e = ex[wo.cur];
  const idx = e.block_kind !== "straight" ? ex.map((_, i) => i).filter((i) => ex[i].block_index === e.block_index) : [wo.cur];
  // le serie non fatte restano nell'allenamento come saltate: non cambiano il programma
  idx.forEach((i) => ex[i].sets.forEach((x) => { if (x.status === "planned") x.status = "skipped"; }));
  const last = Math.max(...idx);
  const next = ex.findIndex((x, i) => i > last && x.sets.some((st) => st.status === "planned"));
  wo.open.clear();
  woSetCur(next >= 0 ? next : null);
  woSave(); woRender(); woScrollToCurrent();
}

async function woAddExercise() {
  const picked = await pickExercise();
  if (!picked) return;
  const list = wo.s.exercises;
  const item = woNewExercise(picked, 0, "");
  let at;
  const cur = wo.cur != null ? list[wo.cur] : null;
  if (cur && cur.block_kind === "straight") {            // nello stesso blocco, subito dopo l'esercizio corrente
    at = wo.cur + 1; item.block_index = cur.block_index; item.block_name = cur.block_name || "";
  } else if (cur) {                                     // superserie e circuiti restano com'erano: blocco nuovo dopo
    at = Math.max(...list.map((x, i) => (x.block_index === cur.block_index ? i : -1))) + 1; item.block_index = Infinity;
  } else {                                              // tutto finito (o allenamento vuoto): in fondo
    at = list.length;
    const last = list.at(-1);
    item.block_index = last && last.block_kind === "straight" ? last.block_index : Infinity;
    item.block_name = last && last.block_kind === "straight" ? last.block_name || "" : "";
  }
  list.splice(at, 0, item);
  woRenumber();
  wo.open.clear();
  if (wo.cur == null) woSetCur(at);
  woSave(); woRender();
  if (wo.cur === at) woScrollToCurrent();
}

// aggiorna il programma di partenza (o ne crea uno) con la struttura di questo allenamento
async function woSaveTemplate(name) {
  const s = wo.s;
  let body = { template_id: s.template_id };
  if (!s.template_id) {
    if (name === undefined) {
      name = await modal({ title: "Salva come programma", html: "Dai un nome al programma: lo ritrovi in Programmi.", input: true, type: "text",
        value: s.name === "Allenamento libero" ? "" : s.name, placeholder: "es. Gambe, Spinta A", ok: "Salva" });
    }
    if (typeof name !== "string" || !name.trim()) return null;
    body = { name: name.trim() };
  }
  try {
    await wo.saving.catch(() => {});
    const out = await (await postJson(`/api/gym/sessions/${s.id}/to-template`, body)).json();
    s.template_id = out.id;
    s.template_blocks = out.blocks;
    if (!body.template_id) s.name = out.name;
    return out;
  } catch (e) {
    alertBox("Programma non salvato", e.message);
    return null;
  }
}

function woTick() {
  clearInterval(wo.timer);
  wo.timer = setInterval(() => {
    const clock = document.getElementById("wo-clock");
    if (!clock || !wo.s) { clearInterval(wo.timer); return; }
    clock.textContent = dur(Math.round((Date.now() - new Date(wo.s.started_at)) / 1000));
    woRestUpdate();
    // modifiche non arrivate al server: si riprova ogni 20 s
    if (!wo.inflight && Date.now() - wo.lastTry > 20000 && woReadBackup()?.pending) woSave().catch(() => {});
  }, 1000);
}

async function woFinish() {
  const s = wo.s;
  const planned = s.exercises.flatMap((x) => x.sets).filter((x) => x.status === "planned").length;
  dashDialog("Termina l'allenamento", `
    ${planned ? `<p class="muted">Restano ${planned} serie non fatte: verranno salvate come non fatte.</p>` : ""}
    <label class="dash-field">Fatica percepita (1-10)<input class="field" type="number" min="1" max="10" name="rpe" value="${s.rpe ?? ""}"></label>
    <label class="dash-field">Note<textarea class="field" name="notes" rows="2">${esc(s.notes || "")}</textarea></label>
    <div class="actions"><button class="btn" data-close>Continua</button><button class="btn primary" data-ok>Termina</button></div>`, (box, close) => {
    box.querySelector("[data-close]").onclick = close;
    box.querySelector("[data-ok]").onclick = async () => {
      const rpe = box.querySelector("[name=rpe]").value;
      s.rpe = rpe ? Math.min(10, Math.max(1, Number(rpe))) : null;
      s.notes = box.querySelector("[name=notes]").value;
      const modified = woModified();
      s.status = "completed"; s.ended_at = new Date().toISOString();
      close();
      let out;
      try {
        out = await woSave();
      } catch (e) {
        s.status = "in_progress"; s.ended_at = null;
        alertBox("Non salvato", e.message);
        return;
      }
      try { localStorage.removeItem(WO_BACKUP); localStorage.removeItem(woCurKey()); localStorage.removeItem(woRestKey()); } catch (_) {}
      if (modified) {
        const answer = s.template_id
          ? await modal({ title: "Salvare le modifiche nel programma?", ok: "Salva",
              html: `Il programma «${esc(s.name)}» prende gli esercizi, le serie, le ripetizioni e i pesi di oggi.` })
          : await modal({ title: "Salvarlo come programma?", ok: "Salva", input: true, type: "text", placeholder: "Nome, es. Gambe",
              html: "Questo allenamento libero diventa un programma da ripetere. Annulla per non salvarlo." });
        if (answer) await woSaveTemplate(s.template_id ? undefined : answer);
      }
      const rec = out.records || [];
      await modal({ title: "Allenamento salvato 💪", cancel: false, html: `${hm(out.duration_s)} · ${out.sets_done} serie · ${n0(out.volume_kg)} kg
        ${rec.length ? `<br>Nuovi record: ${rec.map((r) => `${esc(r.name)} (${r.set})`).join(", ")}` : ""}` });
      location.hash = `#/gym/history/${out.id}`;
    };
  });
}
