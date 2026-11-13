"use strict";
// ---------- modalità workout: una serie alla volta ----------
// La sessione vive qui come documento completo e a ogni modifica viene risalvata (PUT idempotente).
// Le modifiche cambiano solo la sessione, mai il workout di partenza.

const wo = { s: null, cur: null, rest: null, restTimer: null, blockTimer: null, saving: Promise.resolve(), last: {} };
const WO_BACKUP = "workoutBackup";

function woDoc() {
  const s = wo.s;
  return {
    template_id: s.template_id, name: s.name, started_at: s.started_at, ended_at: s.ended_at || null, status: s.status,
    notes: s.notes || "", rpe: s.rpe ?? null, source: "web",
    exercises: s.exercises.map((e) => ({ exercise_id: e.exercise_id, block_index: e.block_index, block_kind: e.block_kind,
      rest_s: e.rest_s, notes: e.notes || "", sets: e.sets })),
  };
}

// ogni modifica viene salvata subito, in ordine; una copia resta anche nel browser
function woSave() {
  const doc = woDoc(), id = wo.s.id;
  try { localStorage.setItem(WO_BACKUP, JSON.stringify({ id, doc })); } catch (_) {}
  wo.saving = wo.saving.then(() => sendJson("PUT", `/api/gym/sessions/${id}`, doc)).then((r) => r.json()).then((out) => {
    document.getElementById("wo-sync")?.replaceChildren("salvato");
    return out;
  }).catch((e) => {
    document.getElementById("wo-sync")?.replaceChildren(`non salvato: ${e.message}`);
    throw e;
  });
  return wo.saving;
}

// ordine in cui si fanno le serie: nei blocchi a giri si alternano gli esercizi del blocco
function woQueue() {
  const q = [], ex = wo.s.exercises;
  const blocks = [...new Set(ex.map((e) => e.block_index))];
  for (const b of blocks) {
    const idx = ex.map((e, i) => i).filter((i) => ex[i].block_index === b);
    if (ex[idx[0]].block_kind === "straight") idx.forEach((i) => ex[i].sets.forEach((_, j) => q.push([i, j])));
    else {
      const rounds = Math.max(1, ...idx.flatMap((i) => ex[i].sets.map((s) => s.round || 1)));
      for (let r = 1; r <= rounds; r++) idx.forEach((i) => ex[i].sets.forEach((s, j) => { if ((s.round || 1) === r) q.push([i, j]); }));
      // serie aggiunte con un giro oltre l'ultimo previsto finiscono comunque in coda
    }
  }
  return q;
}
const woSet = ([i, j]) => wo.s.exercises[i]?.sets[j];
function woNext() {
  return woQueue().find((p) => woSet(p).status === "planned") || null;
}

async function viewWorkout() {
  const { session } = await api("/api/gym/sessions/active");
  if (!session) {
    $view.innerHTML = `<a class="back" href="#/gym">← Palestra</a><div class="card empty">Nessun allenamento in corso. <a href="#/gym">Iniziane uno</a>.</div>`;
    return;
  }
  wo.s = session;
  wo.last = session.last || {};
  wo.cur = woNext();
  woRender();
}

function woRender() {
  clearInterval(wo.blockTimer);
  const s = wo.s;
  const q = woQueue(), done = q.filter((p) => woSet(p).status !== "planned").length;
  const cur = wo.cur && woSet(wo.cur) ? wo.cur : null;
  const e = cur ? s.exercises[cur[0]] : null, set = cur ? woSet(cur) : null;
  const elapsed = Math.round((Date.now() - new Date(s.started_at)) / 1000);
  const inBlock = e ? q.filter((p) => s.exercises[p[0]].block_index === e.block_index) : [];
  const timed = e && ["emom", "amrap", "interval"].includes(e.block_kind);

  $view.innerHTML = `
    <div class="wo-top">
      <a class="back" href="#/gym">← Palestra</a>
      <span class="muted"><span id="wo-clock">${dur(elapsed)}</span> · ${done}/${q.length} serie · <span id="wo-sync">salvato</span></span>
    </div>
    <h1 class="wo-title">${esc(s.name)}</h1>
    ${wo.rest ? `<div class="card wo-rest"><div class="label">Recupero</div><div class="wo-rest-time" id="wo-rest">${dur(Math.max(0, Math.ceil((wo.rest.until - Date.now()) / 1000)))}</div>
      <div class="actions" style="justify-content:center"><button class="btn" data-rest="-15">−15 s</button><button class="btn" data-rest="15">+15 s</button><button class="btn primary" data-rest="skip">Salta recupero</button></div></div>` : ""}
    ${e ? `<div class="card wo-focus">
      ${timed ? `<div class="wo-block-timer"><span class="tag">${BLOCK_KINDS[e.block_kind]}</span> <span id="wo-btimer"></span> <button class="btn small" id="wo-bstart">Avvia timer</button></div>` : ""}
      ${e.block_kind !== "straight" && !timed ? `<div class="tag">${BLOCK_KINDS[e.block_kind]} · giro ${set.round || 1}</div>` : ""}
      <div class="wo-ex">
        ${e.images ? `<img src="${exImg(e.exercise_id)}" alt="" data-tutorial>` : ""}
        <div><h2>${esc(e.name)}</h2>
          <div class="muted">Serie ${e.sets.indexOf(set) + 1} di ${e.sets.length} · ${SET_TYPES[set.set_type]}${wo.last[e.exercise_id] ? ` · ultima volta ${esc(wo.last[e.exercise_id])}` : ""}</div>
          <div class="muted">Obiettivo: ${esc(setTarget(set))}${set.target_rpe ? ` · RPE ${set.target_rpe}` : ""}</div>
          <a href="#/gym/exercises/${encodeURIComponent(e.exercise_id)}" target="_blank" class="muted">Tutorial ↗</a></div>
      </div>
      <div class="wo-inputs">
        ${woStepper("reps", "Ripetizioni", set.reps ?? set.target_reps ?? (set.target_duration_s ? null : 0), 1)}
        ${woStepper("weight_kg", "Kg", set.weight_kg ?? set.target_weight_kg ?? 0, Number(store.get("woStep", "2.5")))}
        ${set.target_duration_s || set.duration_s ? woStepper("duration_s", "Secondi", set.duration_s ?? set.target_duration_s, 5) : ""}
      </div>
      <div class="wo-buttons">
        <button class="btn" id="wo-skip">Salta</button>
        <button class="btn primary big" id="wo-done">✓ Completa</button>
      </div>
      <div class="wo-more">
        <button class="btn small" data-m="add-set">＋ Serie</button>
        <button class="btn small" data-m="warmup">＋ Riscaldamento</button>
        <button class="btn small" data-m="remove-set">− Serie</button>
        <button class="btn small" data-m="replace">Cambia esercizio</button>
        <button class="btn small" data-m="add-ex">＋ Esercizio</button>
        <button class="btn small" data-m="stretch">＋ Stretching</button>
        <button class="btn small" data-m="note">Nota</button>
        <button class="btn small" data-m="step">Passo ${store.get("woStep", "2.5")} kg</button>
      </div>
    </div>` : `<div class="card wo-focus"><h2>Serie finite 💪</h2><p class="muted">Aggiungi altri esercizi o termina l'allenamento.</p>
      <div class="wo-more"><button class="btn" data-m="add-ex">＋ Esercizio</button><button class="btn" data-m="stretch">＋ Stretching</button></div></div>`}
    <div class="card section"><h2>Tutto l'allenamento</h2>
      ${s.exercises.map((x, i) => `<div class="wo-ov-ex${e === x ? " current" : ""}">
        <div class="wo-ov-head"><b>${esc(x.name)}</b>${x.block_kind !== "straight" ? ` <span class="tag">${BLOCK_KINDS[x.block_kind]}</span>` : ""}
          <span class="spacer"></span>
          ${x.sets.every((st) => st.status === "planned") ? `<button class="btn ghost small" data-up="${i}" title="Sposta prima">↑</button><button class="btn ghost small" data-down="${i}" title="Sposta dopo">↓</button>` : ""}
          <button class="btn ghost small" data-rm-ex="${i}" title="Togli dalla sessione">✕</button></div>
        <div class="wo-ov-sets">${x.sets.map((st, j) => `<button class="wo-pill ${st.status}${cur && cur[0] === i && cur[1] === j ? " current" : ""}" data-go="${i}:${j}" title="${SET_TYPES[st.set_type]}">
          ${st.set_type === "warmup" ? "R " : ""}${st.status === "done" ? esc(setDone(st)) || "✓" : st.status === "skipped" ? "saltata" : esc(setTarget(st))}</button>`).join("")}</div>
      </div>`).join("") || `<p class="muted">Nessun esercizio: aggiungine uno.</p>`}
    </div>
    <div class="actions"><button class="btn ghost" id="wo-discard">Scarta allenamento</button><button class="btn primary" id="wo-finish">Termina allenamento</button></div>`;
  woBind(e, set);
  woTick();
}

function woStepper(key, label, value, step) {
  return `<div class="wo-step"><span class="label">${label}</span>
    <div><button class="btn" data-dec="${key}" data-stepv="${step}">−</button>
    <input class="field" type="number" inputmode="decimal" step="any" min="0" data-in="${key}" value="${value ?? ""}">
    <button class="btn" data-inc="${key}" data-stepv="${step}">＋</button></div></div>`;
}

function woRead(set) {
  $view.querySelectorAll("[data-in]").forEach((inp) => {
    const v = inp.value === "" ? null : Number(inp.value);
    set[inp.dataset.in] = inp.dataset.in === "weight_kg" ? v : v == null ? null : Math.round(v);
  });
  if (set.weight_kg === 0 && !set.target_weight_kg) set.weight_kg = null;
}

function woBind(e, set) {
  const $ = (id) => document.getElementById(id);
  $view.querySelectorAll("[data-inc],[data-dec]").forEach((b) => b.addEventListener("click", () => {
    const key = b.dataset.inc || b.dataset.dec, inp = $view.querySelector(`[data-in="${key}"]`);
    const step = Number(b.dataset.stepv) * (b.dataset.inc ? 1 : -1);
    inp.value = Math.max(0, Math.round(((Number(inp.value) || 0) + step) * 100) / 100);
  }));
  $view.querySelectorAll("[data-rest]").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.rest === "skip") wo.rest = null; else wo.rest.until += Number(b.dataset.rest) * 1000;
    woRender();
  }));
  $("wo-done")?.addEventListener("click", () => {
    woRead(set);
    set.status = "done";
    set.completed_at = new Date().toISOString();
    set.started_at = set.started_at || wo.setStart || null;
    const rest = set.rest_s ?? e.rest_s;
    wo.cur = woNext();
    if (rest && wo.cur) wo.rest = { until: Date.now() + rest * 1000 };
    woSave(); woRender();
  });
  $("wo-skip")?.addEventListener("click", () => { set.status = "skipped"; wo.cur = woNext(); woSave(); woRender(); });
  $view.querySelectorAll("[data-go]").forEach((b) => b.addEventListener("click", () => {
    const [i, j] = b.dataset.go.split(":").map(Number);
    const st = wo.s.exercises[i].sets[j];
    if (st.status !== "planned") {                 // riaprire una serie fatta per correggerla
      st.status = "planned";
      woSave();
    }
    wo.cur = [i, j]; wo.rest = null; woRender();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }));
  $view.querySelectorAll("[data-rm-ex]").forEach((b) => b.addEventListener("click", async () => {
    if (!(await confirmBox("Togliere questo esercizio dalla sessione di oggi? Il workout non cambia."))) return;
    wo.s.exercises.splice(Number(b.dataset.rmEx), 1); wo.cur = woNext(); woSave(); woRender();
  }));
  const move = (i, d) => {
    const ex = wo.s.exercises, j = i + d;
    if (j < 0 || j >= ex.length) return;
    [ex[i], ex[j]] = [ex[j], ex[i]];
    [ex[i].block_index, ex[j].block_index] = [ex[j].block_index, ex[i].block_index];
    wo.cur = woNext(); woSave(); woRender();
  };
  $view.querySelectorAll("[data-up]").forEach((b) => b.addEventListener("click", () => move(Number(b.dataset.up), -1)));
  $view.querySelectorAll("[data-down]").forEach((b) => b.addEventListener("click", () => move(Number(b.dataset.down), 1)));
  $view.querySelectorAll("[data-m]").forEach((b) => b.addEventListener("click", () => woMenu(b.dataset.m, e, set)));
  $view.querySelector("[data-tutorial]")?.addEventListener("click", (ev) => {
    const img = ev.target, n = img.dataset.n === "1" ? 0 : 1;
    img.dataset.n = n; img.src = exImg(e.exercise_id, n);
  });
  $("wo-bstart")?.addEventListener("click", () => woBlockTimer(e));
  $("wo-finish").addEventListener("click", woFinish);
  $("wo-discard").addEventListener("click", async () => {
    if (!(await modal({ title: "Scartare l'allenamento?", html: "Non verrà salvato tra gli allenamenti né tra le attività.", ok: "Scarta" }))) return;
    wo.s.status = "discarded"; wo.s.ended_at = new Date().toISOString();
    try { await woSave(); localStorage.removeItem(WO_BACKUP); } catch (_) {}
    location.hash = "#/gym";
  });
  wo.setStart = new Date().toISOString();
}

async function woMenu(action, e, set) {
  const s = wo.s;
  const blank = (extra = {}) => ({ id: uuid4(), round: set?.round || 1, set_type: "normal", status: "planned",
    target_reps: set?.target_reps ?? null, target_weight_kg: set?.target_weight_kg ?? null, target_duration_s: set?.target_duration_s ?? null,
    rest_s: set?.rest_s ?? e?.rest_s ?? null, ...extra });
  if (action === "add-set" && e) e.sets.splice(e.sets.indexOf(set) + 1, 0, blank());
  else if (action === "warmup" && e) {
    const w = blank({ set_type: "warmup", target_weight_kg: set?.target_weight_kg ? Math.round(set.target_weight_kg * 0.5 / 2.5) * 2.5 : null, target_reps: 10, rest_s: 60 });
    e.sets.splice(e.sets.indexOf(set), 0, w);
  } else if (action === "remove-set" && e) {
    const planned = e.sets.filter((x) => x.status === "planned");
    if (planned.length) e.sets.splice(e.sets.lastIndexOf(planned.at(-1)), 1);
  } else if (action === "replace" && e) {
    const ex = await pickExercise();
    if (!ex) return;
    Object.assign(e, { exercise_id: ex.id, name: ex.name, images: ex.images });
  } else if (action === "add-ex" || action === "stretch") {
    const ex = await pickExercise();
    if (!ex) return;
    const block = Math.max(-1, ...s.exercises.map((x) => x.block_index)) + 1;
    const stretch = action === "stretch" || ex.category === "stretching";
    s.exercises.push({ exercise_id: ex.id, name: ex.name, images: ex.images, block_index: block, block_kind: "straight",
      rest_s: stretch ? 15 : 90, notes: "", sets: Array.from({ length: stretch ? 2 : 3 }, () => ({ id: uuid4(), round: 1,
        set_type: "normal", status: "planned", target_reps: stretch ? null : 10, target_duration_s: stretch ? 30 : null, rest_s: stretch ? 15 : 90 })) });
  } else if (action === "note" && e) {
    const text = await modal({ title: "Nota sulla serie", html: "Es. presa più larga, fastidio alla spalla…", input: true, ok: "Salva" });
    if (typeof text !== "string") return;
    set.notes = text;
  } else if (action === "step") {
    const steps = ["1.25", "2.5", "5"];
    store.set("woStep", steps[(steps.indexOf(store.get("woStep", "2.5")) + 1) % steps.length]);
    woRender();
    return;
  } else return;
  wo.cur = action === "add-ex" || action === "stretch" ? (wo.cur || woNext()) : woNext();
  if (set && set.status === "planned" && action !== "remove-set") wo.cur = woQueue().find((p) => woSet(p) === set) || wo.cur;
  woSave(); woRender();
}

function woBlockTimer(e) {
  const block = wo.s.exercises.filter((x) => x.block_index === e.block_index);
  const tpl = block[0];
  // durata: dal workout di partenza; senza, EMOM = un minuto per giro, altrimenti 10 minuti. EMOM vibra ogni minuto
  const tb = wo.s.template_blocks?.[e.block_index] || {};
  const rounds = Math.max(1, ...block.flatMap((x) => x.sets.map((st) => st.round || 1)));
  const cap = tb.time_cap_s || (tpl.block_kind === "emom" ? rounds * 60
    : tpl.block_kind === "interval" && tb.work_s ? rounds * (tb.work_s + (tb.rest_s || 0)) : 600);
  const start = Date.now();
  clearInterval(wo.blockTimer);
  let lastMinute = 0;
  wo.blockTimer = setInterval(() => {
    const el = document.getElementById("wo-btimer");
    if (!el) { clearInterval(wo.blockTimer); return; }
    const t = Math.floor((Date.now() - start) / 1000);
    if (tpl.block_kind === "emom") {
      el.textContent = `minuto ${Math.floor(t / 60) + 1} · ${60 - (t % 60)} s`;
      if (Math.floor(t / 60) > lastMinute) { lastMinute = Math.floor(t / 60); navigator.vibrate?.(300); }
    } else el.textContent = `${dur(Math.max(0, cap - t))} rimasti`;
    if (t >= cap) { clearInterval(wo.blockTimer); el.textContent = "tempo!"; navigator.vibrate?.([300, 100, 300]); }
  }, 500);
}

// breve segnale acustico a fine recupero (se il browser lo permette)
function woBeep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)(), o = ctx.createOscillator();
    o.frequency.value = 880; o.connect(ctx.destination); o.start(); o.stop(ctx.currentTime + 0.25);
  } catch (_) {}
}

function woTick() {
  clearInterval(wo.restTimer);
  wo.restTimer = setInterval(() => {
    const clock = document.getElementById("wo-clock");
    if (!clock) { clearInterval(wo.restTimer); return; }
    clock.textContent = dur(Math.round((Date.now() - new Date(wo.s.started_at)) / 1000));
    const el = document.getElementById("wo-rest");
    if (wo.rest && el) {
      const left = Math.ceil((wo.rest.until - Date.now()) / 1000);
      el.textContent = dur(Math.max(0, left));
      if (left <= 0) {
        wo.rest = null;
        navigator.vibrate?.([200, 100, 200]);
        woBeep();
        woRender();
      }
    }
  }, 500);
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
      s.status = "completed"; s.ended_at = new Date().toISOString();
      close();
      try {
        const out = await woSave();
        try { localStorage.removeItem(WO_BACKUP); } catch (_) {}
        const rec = out.records || [];
        await modal({ title: "Allenamento salvato 💪", cancel: false, html: `${hm(out.duration_s)} · ${out.sets_done} serie · ${n0(out.volume_kg)} kg
          ${rec.length ? `<br>Nuovi record: ${rec.map((r) => `${esc(r.name)} (${r.set})`).join(", ")}` : ""}
          <br>Dal dettaglio puoi aggiornare il workout con le modifiche di oggi o salvarlo come nuovo.` });
        location.hash = `#/gym/history/${out.id}`;
      } catch (e) {
        s.status = "in_progress"; s.ended_at = null;
        alertBox("Non salvato", e.message);
      }
    };
  });
}
