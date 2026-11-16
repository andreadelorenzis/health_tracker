"use strict";
// ---------- palestra: riepilogo, blueprint, libreria esercizi, storico, misure e foto ----------
const BLOCK_KINDS = {
  straight: "Serie classiche", superset: "Superserie", circuit: "Circuito", emom: "EMOM", amrap: "AMRAP", interval: "Intervalli",
};
const SET_TYPES = { warmup: "Riscaldamento", normal: "Normale", drop: "Drop set", failure: "A cedimento", amrap: "Max ripetizioni" };
const GYM_TABS = [["", "Riepilogo"], ["templates", "Programmi"], ["exercises", "Esercizi"], ["history", "Storico"], ["body", "Misure e foto"]];
const exImg = (id, n = 0) => `/api/gym/exercises/${encodeURIComponent(id)}/image/${n}`;
const kg = (v) => (v == null ? "" : `${Number(v).toLocaleString("it-IT", { maximumFractionDigits: 2 })} kg`);
const setTarget = (s) => {
  const reps = s.target_reps_max ? `${s.target_reps}-${s.target_reps_max}` : s.target_reps ?? s.reps;
  const bits = [];
  if (reps != null) bits.push(`${reps} rip.`);
  if (s.target_weight_kg ?? s.weight_kg) bits.push(kg(s.target_weight_kg ?? s.weight_kg));
  if (s.target_duration_s ?? s.duration_s) bits.push(dur(s.target_duration_s ?? s.duration_s));
  return bits.join(" × ") || "libera";
};
const setDone = (s) => [s.reps != null ? `${s.reps}` : "", s.weight_kg ? kg(s.weight_kg) : "", s.duration_s ? dur(s.duration_s) : ""].filter(Boolean).join(" × ");
const uuid4 = () => (crypto.randomUUID ? crypto.randomUUID() : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
  const r = (Math.random() * 16) | 0; return (c === "x" ? r : (r & 3) | 8).toString(16);
}));

// riordino trascinando una maniglia (mouse e touch). onEnd(da, a) riceve le posizioni tra gli elementi `item`.
// Ogni livello annidato deve avere una maniglia con selettore diverso.
function makeSortable(list, { item, handle, onEnd }) {
  list.addEventListener("pointerdown", (ev) => {
    const h = ev.target.closest(handle);
    const el = h && h.closest(item);
    if (!el || el.parentElement !== list) return;
    ev.preventDefault();
    document.activeElement?.blur?.();                  // un campo appena modificato salva prima del riordino
    const items = () => [...list.children].filter((c) => c.matches(item));
    const from = items().indexOf(el);
    el.classList.add("dragging");
    try { h.setPointerCapture(ev.pointerId); } catch (_) {}
    const move = (e) => {
      for (const sib of items()) {
        if (sib === el) continue;
        const r = sib.getBoundingClientRect();
        if (e.clientY < r.top || e.clientY > r.bottom) continue;
        if (e.clientY > r.top + r.height / 2) { if (sib.nextElementSibling !== el) sib.after(el); }
        else if (sib.previousElementSibling !== el) sib.before(el);
        break;
      }
    };
    const up = () => {
      h.removeEventListener("pointermove", move);
      h.removeEventListener("pointerup", up);
      h.removeEventListener("pointercancel", up);
      el.classList.remove("dragging");
      const to = items().indexOf(el);
      if (to !== from) onEnd(from, to);
    };
    h.addEventListener("pointermove", move);
    h.addEventListener("pointerup", up);
    h.addEventListener("pointercancel", up);
  });
}

function gymHeader(tab) {
  return `<h1>Palestra</h1>
    <div class="seg gym-tabs" role="tablist">${GYM_TABS.map(([k, l]) => `<a role="tab" href="#/gym${k ? "/" + k : ""}" aria-pressed="${k === tab}">${l}</a>`).join("")}</div>`;
}

// ----- scelta di un esercizio dalla libreria -----
function pickExercise() {
  return new Promise((resolve) => {
    dashDialog("Scegli un esercizio", `
      <input class="field" name="q" placeholder="Cerca: panca, squat, curl…" autocomplete="off">
      <div class="ex-pick"><p class="muted">Scrivi per cercare, in italiano o in inglese.</p></div>
      <div class="actions"><button class="btn" data-close>Annulla</button></div>`, (box, close) => {
      const $q = box.querySelector("[name=q]"), $list = box.querySelector(".ex-pick");
      let timer = null;
      const search = async () => {
        const q = $q.value.trim();
        const { exercises, muscles } = await (await fetch(`/api/gym/exercises?q=${encodeURIComponent(q)}&limit=40`)).json();
        $list.innerHTML = (exercises.map((e) => `<button class="ex-row" data-id="${esc(e.id)}">
          ${e.images ? `<img src="${exImg(e.id)}" alt="" loading="lazy">` : `<span class="ex-noimg">🏋️</span>`}
          <span><b>${esc(e.name)}</b><small class="muted">${esc(e.muscles_it.join(", "))} · ${esc(e.equipment_it || "")}</small></span></button>`).join("")
          || `<p class="muted">Nessun esercizio trovato.</p>`)
          + (q.length >= 2 ? `<button class="btn ex-create" data-create>＋ Crea «${esc(q)}»</button>` : "");
        $list.querySelectorAll("[data-id]").forEach((b) => b.addEventListener("click", () => {
          close(); resolve(exercises.find((e) => e.id === b.dataset.id));
        }));
        $list.querySelector("[data-create]")?.addEventListener("click", () => {
          // esercizio libero, non presente nella libreria: nome già scritto, muscolo facoltativo
          $list.innerHTML = `<div class="ex-new">
            <input class="field" name="new-name" maxlength="120" value="${esc(q)}" aria-label="Nome dell'esercizio">
            <select class="field" name="new-muscle"><option value="">Muscolo principale (facoltativo)</option>${Object.entries(muscles || {}).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select>
            <div class="actions"><button class="btn" data-back>Indietro</button><button class="btn primary" data-make>Crea e aggiungi</button></div></div>`;
          $list.querySelector("[data-back]").onclick = search;
          $list.querySelector("[data-make]").onclick = async (ev) => {
            const name = $list.querySelector("[name=new-name]").value.trim(), m = $list.querySelector("[name=new-muscle]").value;
            if (name.length < 2) return;
            ev.currentTarget.disabled = true;
            try {
              const e = await postJson("/api/gym/exercises", { name, primary_muscles: m ? [m] : [] }).then((r) => r.json());
              close(); resolve({ ...e, images: 0 });
            } catch (err) { ev.currentTarget.disabled = false; alertBox("Esercizio non creato", err.message); }
          };
          $list.querySelector("[name=new-name]").focus();
        });
      };
      $q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 200); });
      box.querySelector("[data-close]").onclick = () => { close(); resolve(null); };
      $q.focus();
      search();
    });
  });
}

// ----- riepilogo -----
async function viewGymOverview() {
  const [p, sessions, templates] = await Promise.all([api("/api/gym/progress?days=30"), api("/api/gym/sessions?limit=6"), api("/api/gym/templates")]);
  const active = p.active;
  const lastWeek = p.weekly[p.weekly.length - 1];
  $view.innerHTML = `${gymHeader("")}
    ${active ? `<a class="card active-session" href="#/gym/session">
        <b>⏱ Allenamento in corso: ${esc(active.name)}</b>
        <span class="muted">${active.sets_done}/${active.sets_total} serie · iniziato alle ${timeFmt.format(new Date(active.started_at))} — tocca per continuare</span></a>`
      : `<div class="card start-card"><h2>Inizia un allenamento</h2>
        <div class="start-list">${templates.templates.map((t) => `<button class="btn" data-start="${t.id}"><b>${esc(t.name)}</b><small>${t.exercise_count} esercizi · ${t.set_count} serie</small></button>`).join("")}
          <button class="btn" data-start=""><b>Allenamento libero</b><small>aggiungi gli esercizi strada facendo</small></button></div></div>`}
    <div class="grid kpis section">
      ${kpi("Sessioni (30 giorni)", p.sessions)}
      ${kpi("Questa settimana", lastWeek ? n0(lastWeek.volume_kg) : 0, "kg", lastWeek ? `${lastWeek.sessions} sessioni · ${lastWeek.sets} serie` : "volume sollevato")}
      ${kpi("Record recenti", p.records.length, "", p.records[0] ? `${esc(p.records[0].name)} ${p.records[0].set}` : "")}
    </div>
    ${p.weekly.length ? `<div class="card section"><h2>Volume per settimana <span class="muted" style="font-weight:400">(kg sollevati, senza riscaldamento)</span></h2>
      <div class="chart"><canvas id="gym-volume"></canvas></div></div>` : ""}
    <div class="grid two section">
      <div class="card"><h2>Muscoli allenati <span class="muted" style="font-weight:400">(serie, 7 giorni)</span></h2>
        ${p.muscles_7.length ? `<div class="bars">${p.muscles_7.map((m) => `<div><span>${esc(m.muscle_it)}</span><i style="width:${Math.min(100, (m.sets / p.muscles_7[0].sets) * 100)}%"></i><b>${m.sets}</b></div>`).join("")}</div>`
          : `<p class="muted">Nessuna serie negli ultimi 7 giorni.</p>`}</div>
      <div class="card"><h2>Record recenti</h2>
        ${p.records.length ? `<div class="dash-list">${p.records.map((r) => `<a href="#/gym/exercises/${encodeURIComponent(r.exercise_id)}"><span>${shortDate.format(new Date(r.date))}</span><b>${esc(r.name)}</b><span class="muted">${r.set}</span></a>`).join("")}</div>`
          : `<p class="muted">I record compaiono quando superi un tuo massimo (1RM stimato).</p>`}</div>
    </div>
    <div class="card section"><h2>Ultime sessioni</h2>${sessionListHtml(sessions.sessions)}</div>`;

  $view.querySelectorAll("[data-start]").forEach((b) => b.addEventListener("click", () => startWorkout(b.dataset.start ? Number(b.dataset.start) : null)));
  if (p.weekly.length) {
    chart("gym-volume", {
      type: "bar",
      data: { labels: p.weekly.map((w) => shortDate.format(new Date(w.week))),
              datasets: [{ data: p.weekly.map((w) => w.volume_kg), backgroundColor: css("--accent"), borderRadius: 6, maxBarThickness: 34 }] },
      options: baseChartOptions({ plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
        title: (i) => `Settimana del ${i[0].label}`, label: (i) => { const w = p.weekly[i.dataIndex]; return `${n0(w.volume_kg)} kg · ${w.sessions} sessioni · ${w.sets} serie`; } } } } }),
    });
  }
}

async function startWorkout(templateId) {
  try {
    await postJson("/api/gym/sessions", { template_id: templateId, id: uuid4() });
    location.hash = "#/gym/session";
  } catch (e) { alertBox("Non riesco ad avviare l'allenamento", e.message); }
}

function sessionListHtml(list) {
  if (!list.length) return `<p class="muted">Ancora nessun allenamento registrato.</p>`;
  return `<div class="gym-sessions">${list.map((s) => `<a href="#/gym/history/${s.id}" class="act-item">
    <span class="act-icon">${s.status === "in_progress" ? "⏱" : "🏋️"}</span>
    <span class="act-main"><b>${esc(s.name)}</b> <span class="muted">${dateFmt.format(new Date(s.started_at))}</span>
      <span class="muted">${esc(s.exercises.map((e) => e.name).slice(0, 4).join(" · "))}${s.exercises.length > 4 ? "…" : ""}</span></span>
    <span class="act-bits">${hm(s.duration_s)} · ${s.sets_done} serie${s.volume_kg ? ` · ${n0(s.volume_kg)} kg` : ""}${s.rpe ? ` · fatica ${n0(s.rpe)}/10` : ""}</span></a>`).join("")}</div>`;
}

// ----- blueprint -----
async function viewTemplates() {
  const [{ templates }, archived, active] = await Promise.all([
    api("/api/gym/templates"), api("/api/gym/templates?archived=true"), api("/api/gym/sessions/active")]);
  const old = archived.templates.filter((t) => t.archived);
  const locked = !!active.session;
  $view.innerHTML = `${gymHeader("templates")}
    ${locked ? `<div class="card notice">C'è un allenamento in corso: i programmi si modificano dopo averlo terminato, oppure con «Salva programma» dall'allenamento.</div>` : ""}
    <div class="act-top"><h2 style="margin:0">I miei programmi</h2>${locked ? "" : `<a class="btn primary" href="#/gym/templates/new">＋ Nuovo programma</a>`}</div>
    ${templates.length ? templates.map((t) => templateCardHtml(t, locked)).join("") : `<div class="card empty">Nessun programma. Creane uno con il pulsante qui sopra, oppure chiedi all'assistente.</div>`}
    ${old.length ? `<details class="card section"><summary>Archiviati (${old.length})</summary>${old.map((t) => `<div class="tpl-row"><b>${esc(t.name)}</b>
      ${locked ? "" : `<button class="btn small" data-unarchive="${t.id}">Ripristina</button><button class="btn ghost small" data-del="${t.id}">🗑</button>`}</div>`).join("")}</details>` : ""}`;
  const act = (sel, fn) => $view.querySelectorAll(sel).forEach((b) => b.addEventListener("click", async () => {
    try { await fn(b); await route(); } catch (e) { alertBox("Errore", e.message); }
  }));
  $view.querySelectorAll("[data-start]").forEach((b) => b.addEventListener("click", () => startWorkout(Number(b.dataset.start))));
  act("[data-dup]", (b) => postJson(`/api/gym/templates/${b.dataset.dup}/duplicate`, {}));
  act("[data-archive]", (b) => postJson(`/api/gym/templates/${b.dataset.archive}/archive`, {}));
  act("[data-unarchive]", (b) => authFetch(`/api/gym/templates/${b.dataset.unarchive}/archive?archived=false`, { method: "POST" }));
  $view.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!(await confirmBox("Eliminare definitivamente questo programma?"))) return;
    try { await authFetch(`/api/gym/templates/${b.dataset.del}`, { method: "DELETE" }); await route(); } catch (e) { alertBox("Errore", e.message); }
  }));
}

function templateCardHtml(t, locked) {
  return `<div class="card tpl">
    <div class="card-head"><h2>${esc(t.name)}</h2><span class="muted">${t.exercise_count} esercizi · ${t.set_count} serie</span></div>
    ${t.notes ? `<p class="muted">${esc(t.notes)}</p>` : ""}
    ${t.blocks.map((b) => `<div class="tpl-block">${b.kind !== "straight" || b.name ? `<div class="tag">${esc(b.name || BLOCK_KINDS[b.kind])}${b.rounds > 1 ? ` · ${b.rounds} giri` : ""}</div>` : ""}
      ${b.exercises.map((e) => `<div class="tpl-ex"><span>${esc(e.name)}</span><span class="muted">${e.sets.length}× ${esc(setTarget({ target_reps: e.sets.at(-1).reps, target_reps_max: e.sets.at(-1).reps_max, target_weight_kg: e.sets.at(-1).weight_kg, target_duration_s: e.sets.at(-1).duration_s }))}</span></div>`).join("")}</div>`).join("")}
    <div class="actions">
      ${locked ? "" : `<button class="btn ghost small" data-archive="${t.id}">Archivia</button><button class="btn small" data-dup="${t.id}">Duplica</button>
      <a class="btn small" href="#/gym/templates/${t.id}">Modifica</a><button class="btn primary small" data-start="${t.id}">Inizia</button>`}
    </div></div>`;
}

async function viewTemplateEditor(id) {
  const t = id === "new" ? { name: "", notes: "", blocks: [] } : await api(`/api/gym/templates/${id}`);
  const draft = JSON.parse(JSON.stringify({ name: t.name, notes: t.notes, blocks: t.blocks }));
  const num = (v) => (v === "" || v == null ? null : Number(v));

  const render = () => {
    $view.innerHTML = `<a class="back" href="#/gym/templates">← Programmi</a>
      <h1>${id === "new" ? "Nuovo programma" : "Modifica programma"}</h1>
      <div class="card">
        <input class="field wide-field" data-f="name" placeholder="Nome (es. Spinta A, Gambe, Full body)" value="${esc(draft.name)}" maxlength="120">
        <textarea class="field" data-f="notes" rows="2" placeholder="Note (facoltative)">${esc(draft.notes)}</textarea>
      </div>
      <div class="tpl-blocks">${draft.blocks.map((b, bi) => `<div class="card section tpl-edit-block" data-block="${bi}">
        <div class="block-head">
          <span class="drag-handle" data-drag="block" title="Trascina per riordinare i blocchi">⠿</span>
          <select class="field" data-b="${bi}" data-k="kind">${Object.entries(BLOCK_KINDS).map(([k, l]) => `<option value="${k}"${k === b.kind ? " selected" : ""}>${l}</option>`).join("")}</select>
          <input class="field" data-b="${bi}" data-k="name" placeholder="Nome blocco (es. Riscaldamento)" value="${esc(b.name || "")}">
          ${b.kind !== "straight" ? `<label class="mini">Giri <input class="field" type="number" min="1" max="50" data-b="${bi}" data-k="rounds" value="${b.rounds || 1}"></label>` : ""}
          ${["emom", "amrap"].includes(b.kind) ? `<label class="mini">Minuti <input class="field" type="number" min="1" data-b="${bi}" data-k="time_cap_min" value="${b.time_cap_s ? b.time_cap_s / 60 : ""}"></label>` : ""}
          ${b.kind === "interval" ? `<label class="mini">Lavoro s <input class="field" type="number" min="1" data-b="${bi}" data-k="work_s" value="${b.work_s ?? ""}"></label>
            <label class="mini">Recupero s <input class="field" type="number" min="0" data-b="${bi}" data-k="rest_s" value="${b.rest_s ?? ""}"></label>` : ""}
          <span class="spacer"></span>
          <button class="btn ghost small" data-del-block="${bi}" title="Togli blocco">✕</button>
        </div>
        ${b.exercises.map((e, ei) => `<div class="tpl-edit-ex">
          <div class="ex-head"><span class="drag-handle" data-drag="ex" title="Trascina per riordinare gli esercizi">⠿</span>${e.exercise_id && !e.exercise_id.startsWith("custom-") ? `<img src="${exImg(e.exercise_id)}" alt="" loading="lazy">` : ""}<b>${esc(e.name || e.exercise_id)}</b>
            <label class="mini">Recupero s <input class="field" type="number" min="0" data-b="${bi}" data-e="${ei}" data-k="rest_s" value="${e.rest_s ?? ""}"></label>
            <button class="btn ghost small" data-swap-ex="${bi}:${ei}" title="Scegli un altro esercizio, tenendo le serie" aria-label="Cambia esercizio">✎</button>
            <button class="btn ghost small" data-del-ex="${bi}:${ei}" title="Togli esercizio">✕</button></div>
          <table class="items set-table"><thead><tr><th></th><th>Tipo</th><th>Rip.</th><th>Max</th><th>kg</th><th>Sec.</th><th></th></tr></thead><tbody data-sets="${bi}:${ei}">
          ${e.sets.map((s, si) => `<tr>
            <td><span class="drag-handle" data-drag="set" title="Trascina per riordinare le serie">⠿</span></td>
            <td><select class="field" data-b="${bi}" data-e="${ei}" data-s="${si}" data-k="type">${Object.entries(SET_TYPES).map(([k, l]) => `<option value="${k}"${k === s.type ? " selected" : ""}>${l}</option>`).join("")}</select></td>
            ${["reps", "reps_max", "weight_kg", "duration_s"].map((k) => `<td><input class="field" type="number" min="0" step="${k === "weight_kg" ? "0.25" : "1"}" data-b="${bi}" data-e="${ei}" data-s="${si}" data-k="${k}" value="${s[k] ?? ""}"></td>`).join("")}
            <td><button class="btn ghost small" data-del-set="${bi}:${ei}:${si}" title="Togli serie">✕</button></td></tr>`).join("")}
          </tbody></table>
          <button class="btn small" data-add-set="${bi}:${ei}">＋ Serie</button>
        </div>`).join("")}
        <button class="btn small" data-add-ex="${bi}">＋ Esercizio</button>
      </div>`).join("")}</div>
      <div class="actions" style="justify-content:flex-start">
        <button class="btn" data-add-block="straight">＋ Blocco di serie</button>
        <button class="btn" data-add-block="superset">＋ Superserie / circuito</button>
      </div>
      <div class="actions"><a class="btn" href="#/gym/templates">Annulla</a><button class="btn primary" id="tpl-save">Salva programma</button></div>`;
    bind();
  };

  const bind = () => {
    $view.querySelectorAll("[data-f]").forEach((el) => el.addEventListener("input", () => { draft[el.dataset.f] = el.value; }));
    $view.querySelectorAll("[data-k]").forEach((el) => el.addEventListener("change", () => {
      const b = draft.blocks[el.dataset.b], k = el.dataset.k;
      if (el.dataset.s != null) {
        const s = b.exercises[el.dataset.e].sets[el.dataset.s];
        s[k] = k === "type" ? el.value : num(el.value);
      } else if (el.dataset.e != null) b.exercises[el.dataset.e][k] = num(el.value);
      else if (k === "kind") { b.kind = el.value; render(); }
      else if (k === "name") b.name = el.value;
      else if (k === "time_cap_min") b.time_cap_s = el.value ? Number(el.value) * 60 : null;
      else b[k] = num(el.value);
    }));
    const on = (sel, fn) => $view.querySelectorAll(sel).forEach((el) => el.addEventListener("click", () => fn(el)));
    on("[data-add-block]", (el) => { draft.blocks.push({ kind: el.dataset.addBlock, rounds: el.dataset.addBlock === "straight" ? 1 : 3, name: "", exercises: [] }); render(); addExercise(draft.blocks.length - 1); });
    on("[data-del-block]", (el) => { draft.blocks.splice(Number(el.dataset.delBlock), 1); render(); });
    // trascinamento: blocchi nella pagina, esercizi nel loro blocco, serie nel loro esercizio
    const mv = (arr, from, to) => { arr.splice(to, 0, arr.splice(from, 1)[0]); render(); };
    makeSortable($view.querySelector(".tpl-blocks"), { item: ".tpl-edit-block", handle: '[data-drag="block"]', onEnd: (a, b) => mv(draft.blocks, a, b) });
    $view.querySelectorAll("[data-block]").forEach((el) => makeSortable(el, { item: ".tpl-edit-ex", handle: '[data-drag="ex"]',
      onEnd: (a, b) => mv(draft.blocks[el.dataset.block].exercises, a, b) }));
    $view.querySelectorAll("tbody[data-sets]").forEach((el) => {
      const [b, e] = el.dataset.sets.split(":").map(Number);
      makeSortable(el, { item: "tr", handle: '[data-drag="set"]', onEnd: (from, to) => mv(draft.blocks[b].exercises[e].sets, from, to) });
    });
    on("[data-add-ex]", (el) => addExercise(Number(el.dataset.addEx)));
    on("[data-swap-ex]", async (el) => {
      const [b, e] = el.dataset.swapEx.split(":").map(Number);
      const ex = await pickExercise();
      if (!ex) return;
      Object.assign(draft.blocks[b].exercises[e], { exercise_id: ex.id, name: ex.name });
      render();
    });
    on("[data-del-ex]", (el) => { const [b, e] = el.dataset.delEx.split(":").map(Number); draft.blocks[b].exercises.splice(e, 1); render(); });
    on("[data-add-set]", (el) => { const [b, e] = el.dataset.addSet.split(":").map(Number); const sets = draft.blocks[b].exercises[e].sets; sets.push({ ...(sets.at(-1) || { type: "normal" }) }); render(); });
    on("[data-del-set]", (el) => { const [b, e, s] = el.dataset.delSet.split(":").map(Number); const sets = draft.blocks[b].exercises[e].sets; if (sets.length > 1) sets.splice(s, 1); render(); });
    document.getElementById("tpl-save").onclick = save;
  };

  async function addExercise(bi) {
    const ex = await pickExercise();
    if (!ex) return;
    draft.blocks[bi].exercises.push({ exercise_id: ex.id, name: ex.name, rest_s: ex.category === "stretching" ? null : 90,
      sets: [{ type: "normal", reps: 10, weight_kg: null }, { type: "normal", reps: 10 }, { type: "normal", reps: 10 }].slice(0, draft.blocks[bi].kind === "straight" ? 3 : 1) });
    render();
  }

  async function save() {
    if (!draft.name.trim()) { alertBox("Manca il nome", "Dai un nome al programma."); return; }
    const blocks = draft.blocks.filter((b) => b.exercises.length).map((b) => ({ ...b,
      exercises: b.exercises.map(({ name, ...e }) => e) }));
    try {
      if (id === "new") await postJson("/api/gym/templates", { ...draft, blocks });
      else await sendJson("PUT", `/api/gym/templates/${id}`, { ...draft, blocks });
      location.hash = "#/gym/templates";
    } catch (e) { alertBox("Programma non salvato", e.message); }
  }
  render();
}

// ----- libreria esercizi -----
async function viewExercises() {
  const q = store.get("gymQ", ""), muscle = store.get("gymMuscle", "");
  const data = await api(`/api/gym/exercises?q=${encodeURIComponent(q)}&muscle=${encodeURIComponent(muscle)}&limit=80`);
  $view.innerHTML = `${gymHeader("exercises")}
    <div class="food-controls">
      <input class="field" id="ex-q" placeholder="Cerca un esercizio" value="${esc(q)}">
      <select class="field" id="ex-m"><option value="">Tutti i muscoli</option>${Object.values(data.muscles).map((m) => `<option${m === muscle ? " selected" : ""}>${esc(m)}</option>`).join("")}</select>
      <span class="spacer"></span><button class="btn" id="ex-new">＋ Esercizio personalizzato</button>
    </div>
    <div class="ex-grid section">${data.exercises.map((e) => `<a class="card ex-card" href="#/gym/exercises/${encodeURIComponent(e.id)}">
      ${e.images ? `<img src="${exImg(e.id)}" alt="" loading="lazy">` : `<div class="ex-noimg big">🏋️</div>`}
      <b>${esc(e.name)}</b><small class="muted">${esc(e.muscles_it.join(", "))}${e.equipment_it ? ` · ${esc(e.equipment_it)}` : ""}</small></a>`).join("")
      || `<div class="card empty">Nessun esercizio trovato.</div>`}</div>`;
  let timer = null;
  document.getElementById("ex-q").addEventListener("input", (e) => { clearTimeout(timer); timer = setTimeout(() => { store.set("gymQ", e.target.value); route(); }, 350); });
  document.getElementById("ex-m").addEventListener("change", (e) => { store.set("gymMuscle", e.target.value); route(); });
  document.getElementById("ex-new").addEventListener("click", () => dashDialog("Esercizio personalizzato", `
    <input class="field" name="name" placeholder="Nome" maxlength="120">
    <select class="field" name="muscle"><option value="">Muscolo principale</option>${Object.entries(data.muscles).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select>
    <input class="field" name="video" placeholder="Link a un video tutorial (facoltativo)">
    <div class="actions"><button class="btn" data-close>Annulla</button><button class="btn primary" data-ok>Crea</button></div>`, (box, close) => {
    box.querySelector("[data-close]").onclick = close;
    box.querySelector("[data-ok]").onclick = async () => {
      const name = box.querySelector("[name=name]").value.trim(), m = box.querySelector("[name=muscle]").value;
      if (name.length < 2) return;
      try {
        const e = await postJson("/api/gym/exercises", { name, primary_muscles: m ? [m] : [], video_url: box.querySelector("[name=video]").value.trim() }).then((r) => r.json());
        close(); location.hash = `#/gym/exercises/${encodeURIComponent(e.id)}`;
      } catch (err) { alertBox("Errore", err.message); }
    };
  }));
}

async function viewExercise(id) {
  const e = await api(`/api/gym/exercises/${encodeURIComponent(id)}`);
  const h = e.history;
  $view.innerHTML = `<a class="back" href="#/gym/exercises">← Esercizi</a>
    <h1>${esc(e.name)}</h1>
    <p class="sub">${esc(e.name_en && e.name_en !== e.name ? e.name_en + " · " : "")}${esc(e.muscles_it.join(", "))}${e.equipment_it ? ` · ${esc(e.equipment_it)}` : ""}${e.level ? ` · ${esc(e.level)}` : ""}</p>
    ${e.images ? `<div class="ex-images">${Array.from({ length: e.images }, (_, i) => `<img src="${exImg(e.id, i)}" alt="Posizione ${i + 1}">`).join("")}</div>` : ""}
    <div class="actions" style="justify-content:flex-start">
      ${e.video_url ? `<a class="btn" href="${esc(e.video_url)}" target="_blank" rel="noopener">▶ Video tutorial</a>` : ""}
      <a class="btn" href="${esc(e.video_search)}" target="_blank" rel="noopener">🔎 Cerca video</a>
      <button class="btn ghost" id="ex-video">Imposta link video</button>
    </div>
    ${e.instructions.length ? `<div class="card section"><h2>Come si esegue <span class="muted" style="font-weight:400">(in inglese)</span></h2><ol>${e.instructions.map((s) => `<li>${esc(s)}</li>`).join("")}</ol></div>` : ""}
    ${e.notes ? `<div class="card section"><h2>Note</h2><p>${esc(e.notes)}</p></div>` : ""}
    <div class="card section"><h2>I tuoi progressi</h2>
      ${h.sessions.length ? `<p class="muted">Miglior 1RM stimato: <b>${kg(h.best.e1rm)}</b> (${esc(h.best.set)}, ${shortDate.format(new Date(h.best.date))})</p>
        <div class="chart"><canvas id="ex-chart"></canvas></div>
        <div class="table-wrap"><table class="runs"><thead><tr><th>Data</th><th>Serie</th><th class="num">Volume</th><th class="num">1RM stim.</th></tr></thead>
        <tbody>${h.sessions.slice().reverse().map((s) => `<tr data-session="${s.session_id}"><td>${shortDate.format(new Date(s.date))}</td>
          <td style="white-space:normal">${s.sets.map((x) => esc(setDone(x)) || "–").join(", ")}</td><td class="num">${n0(s.volume_kg)} kg</td><td class="num">${s.best_e1rm ? kg(s.best_e1rm) : "–"}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="muted">Non hai ancora fatto questo esercizio.</p>`}</div>
    ${e.is_custom ? `<div class="actions"><button class="btn ghost" id="ex-del">Elimina esercizio</button></div>` : ""}`;
  $view.querySelectorAll("tr[data-session]").forEach((tr) => tr.addEventListener("click", () => (location.hash = `#/gym/history/${tr.dataset.session}`)));
  document.getElementById("ex-video").onclick = () => dashDialog("Link al video tutorial", `
    <input class="field" name="url" placeholder="https://…" value="${esc(e.video_url || "")}">
    <div class="actions"><button class="btn" data-close>Annulla</button><button class="btn primary" data-ok>Salva</button></div>`, (box, close) => {
    box.querySelector("[data-close]").onclick = close;
    box.querySelector("[data-ok]").onclick = async () => {
      try { await sendJson("PATCH", `/api/gym/exercises/${encodeURIComponent(id)}`, { video_url: box.querySelector("input").value.trim() }); close(); route(); }
      catch (err) { alertBox("Errore", err.message); }
    };
  });
  document.getElementById("ex-del")?.addEventListener("click", async () => {
    if (!(await confirmBox("Eliminare questo esercizio personalizzato?"))) return;
    try { await authFetch(`/api/gym/exercises/${encodeURIComponent(id)}`, { method: "DELETE" }); location.hash = "#/gym/exercises"; } catch (err) { alertBox("Errore", err.message); }
  });
  const pts = h.sessions.filter((s) => s.best_e1rm);
  if (pts.length) {
    chart("ex-chart", { type: "line", data: { labels: pts.map((s) => shortDate.format(new Date(s.date))),
      datasets: [{ data: pts.map((s) => s.best_e1rm), borderColor: css("--accent"), backgroundColor: css("--accent"), tension: 0.25, pointRadius: 3 }] },
      options: baseChartOptions({ plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: { label: (i) => `1RM stimato ${kg(i.raw)}` } } } }) });
  }
}

// ----- storico -----
async function viewGymHistory() {
  const { sessions } = await api("/api/gym/sessions?limit=200");
  $view.innerHTML = `${gymHeader("history")}<div class="card">${sessionListHtml(sessions)}</div>`;
}

function sessionDetailHtml(s) {
  return s.exercises.map((e) => `<div class="sess-ex">
    <div class="card-head"><b>${esc(e.name)}</b><span class="muted">${e.volume_kg ? `${n0(e.volume_kg)} kg` : ""}</span></div>
    <table class="items"><thead><tr><th>#</th><th>Obiettivo</th><th>Fatto</th><th class="hide-sm">FC</th></tr></thead><tbody>
    ${e.sets.map((x, i) => `<tr class="set-${x.status}"><td>${i + 1}</td><td>${esc(setTarget(x))}</td>
      <td>${x.status === "done" ? esc(setDone(x)) || "✓" : x.status === "skipped" ? "saltata" : "–"}${x.rest_taken_s != null ? `<br><small class="muted">recupero ${dur(x.rest_taken_s)}</small>` : ""}</td>
      <td class="hide-sm">${x.hr_avg ? `${n0(x.hr_avg)} / ${n0(x.hr_max)} bpm` : ""}</td></tr>`).join("")}</tbody></table></div>`).join("");
}

async function viewGymSession(id) {
  const s = await api(`/api/gym/sessions/${id}`);
  if (s.status === "in_progress") { location.hash = "#/gym/session"; return; }
  $view.innerHTML = `<a class="back" href="#/gym/history">← Storico</a>
    <h1>${esc(s.name)}</h1>
    <p class="sub">${dateFmt.format(new Date(s.started_at))} alle ${timeFmt.format(new Date(s.started_at))} · ${hm(s.duration_s)}${s.status === "discarded" ? " · scartato" : ""}</p>
    <div class="grid kpis">
      ${kpi("Serie fatte", `${s.sets_done}/${s.sets_total}`, "", s.sets_skipped ? `${s.sets_skipped} saltate` : "")}
      ${kpi("Volume", n0(s.volume_kg), "kg")}
      ${kpi("Fatica percepita", s.rpe ?? "–", s.rpe ? "/10" : "")}
      ${s.records?.length ? kpi("Record", s.records.length, "", esc(s.records.map((r) => r.name).join(", "))) : ""}
    </div>
    ${s.notes ? `<div class="card"><p>${esc(s.notes)}</p></div>` : ""}
    <div class="card section">${sessionDetailHtml(s)}</div>
    <div class="actions">
      ${s.run_id ? `<a class="btn" href="#/run/${s.run_id}">Attività collegata</a>` : ""}
      <button class="btn" id="to-new">Salva come nuovo programma</button>
      ${s.template_id ? `<button class="btn" id="to-tpl">Aggiorna il programma</button>` : ""}
      <button class="btn ghost" id="sess-del">Elimina</button>
    </div>`;
  document.getElementById("to-new").onclick = async () => {
    try { await postJson(`/api/gym/sessions/${id}/to-template`, { name: `${s.name} (${shortDate.format(new Date(s.started_at))})` }); location.hash = "#/gym/templates"; }
    catch (e) { alertBox("Errore", e.message); }
  };
  document.getElementById("to-tpl")?.addEventListener("click", async () => {
    if (!(await modal({ title: "Aggiornare il programma?", html: "Esercizi, serie, ripetizioni e pesi del programma diventano quelli di questa sessione.", ok: "Aggiorna" }))) return;
    try { await postJson(`/api/gym/sessions/${id}/to-template`, { template_id: s.template_id }); location.hash = "#/gym/templates"; }
    catch (e) { alertBox("Errore", e.message); }
  });
  document.getElementById("sess-del").onclick = async () => {
    if (!(await confirmBox("Eliminare questo allenamento?"))) return;
    try { await authFetch(`/api/gym/sessions/${id}`, { method: "DELETE" }); location.hash = "#/gym/history"; } catch (e) { alertBox("Errore", e.message); }
  };
}

// ----- misure e foto -----
async function viewBody() {
  const [m, media] = await Promise.all([api("/api/gym/measurements"), authFetch("/api/gym/media").then((r) => r.json())]);
  const byKind = new Map();
  for (const x of m.measurements) (byKind.get(x.kind) || byKind.set(x.kind, []).get(x.kind)).push(x);
  $view.innerHTML = `${gymHeader("body")}
    <div class="card"><h2>Nuova misura</h2>
      <form class="food-controls" id="m-form">
        <select class="field" name="kind">${Object.entries(m.kinds).map(([k, [l, u]]) => `<option value="${k}">${esc(l)} (${u})</option>`).join("")}</select>
        <input class="field" name="value" type="number" step="0.1" min="0" placeholder="Valore" required>
        <input class="field" name="ts" type="datetime-local" value="${localInputValue()}">
        <button class="btn primary">Salva</button>
      </form></div>
    <div class="grid kpis section">${[...byKind].map(([k, list]) => {
      const last = list[0], prev = list[1];
      const delta = prev ? last.value - prev.value : null;
      return kpi(esc(last.label), n1(last.value), last.unit, `${shortDate.format(new Date(last.ts))}${delta ? ` · ${delta > 0 ? "+" : ""}${n1(delta)} ${last.unit}` : ""}`);
    }).join("") || `<p class="muted">Nessuna misura. Il peso e la composizione corporea di Samsung sono in Altri dati.</p>`}</div>
    ${m.measurements.length ? `<details class="card section"><summary>Tutte le misure (${m.measurements.length})</summary>
      <table class="items"><tbody>${m.measurements.map((x) => `<tr><td>${dateFmt.format(new Date(x.ts))}</td><td>${esc(x.label)}</td><td>${n1(x.value)} ${x.unit}</td>
        <td><button class="btn ghost small" data-del-m="${x.id}">✕</button></td></tr>`).join("")}</tbody></table></details>` : ""}
    <div class="card section"><div class="card-head"><h2>Foto e video di progresso</h2>
      <label class="btn">＋ Aggiungi<input type="file" id="media-file" accept="image/*,video/*" hidden></label></div>
      <p class="muted">Restano solo sul tuo server e si vedono solo con il token. Tocca due foto per confrontarle.</p>
      <div class="media-grid">${media.media.map((x) => `<button class="media-item" data-media="${x.id}" data-kind="${x.kind}" data-mime="${esc(x.mime)}">
        <span class="media-thumb">${x.kind === "video" ? "▶" : "…"}</span><small>${shortDate.format(new Date(x.ts))}${x.tag ? ` · ${esc(x.tag)}` : ""}</small></button>`).join("") || `<p class="muted">Nessuna foto.</p>`}</div>
      <div id="compare"></div></div>`;

  document.getElementById("m-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    try { await postJson("/api/gym/measurements", { kind: f.kind, value: Number(f.value), ts: f.ts || null }); route(); } catch (err) { alertBox("Errore", err.message); }
  });
  $view.querySelectorAll("[data-del-m]").forEach((b) => b.addEventListener("click", async () => {
    try { await authFetch(`/api/gym/measurements/${b.dataset.delM}`, { method: "DELETE" }); route(); } catch (err) { alertBox("Errore", err.message); }
  }));
  document.getElementById("media-file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const tag = await modal({ title: "Che foto è?", html: "Scrivi fronte, lato o retro (facoltativo).", input: true, type: "text", ok: "Carica" });
    const fd = new FormData();
    fd.append("file", file); fd.append("tag", typeof tag === "string" ? tag : "");
    try { await authFetch("/api/gym/media", { method: "POST", body: fd }); route(); } catch (err) { alertBox("Caricamento non riuscito", err.message); }
  });
  // le foto si caricano con il token, come blob: non sono mai file pubblici
  const urls = new Map(), picked = [];
  const blobUrl = async (id) => urls.get(id) || urls.set(id, URL.createObjectURL(await (await authFetch(`/api/gym/media/${id}/file`)).blob())).get(id);
  $view.querySelectorAll("[data-media]").forEach(async (b) => {
    if (b.dataset.kind === "photo") {
      try { b.querySelector(".media-thumb").innerHTML = `<img src="${await blobUrl(b.dataset.media)}" alt="">`; } catch (_) {}
    }
    b.addEventListener("click", async () => {
      const id = b.dataset.media;
      if (b.dataset.kind === "video") { window.open(await blobUrl(id), "_blank"); return; }
      const i = picked.indexOf(id);
      i >= 0 ? picked.splice(i, 1) : picked.push(id);
      if (picked.length > 2) picked.shift();
      $view.querySelectorAll("[data-media]").forEach((x) => x.classList.toggle("picked", picked.includes(x.dataset.media)));
      document.getElementById("compare").innerHTML = picked.length ? `<div class="compare">${(await Promise.all(picked.map(blobUrl))).map((u) => `<img src="${u}" alt="">`).join("")}</div>
        <div class="actions"><button class="btn ghost small" id="media-del">Elimina ${picked.length === 1 ? "la foto selezionata" : "le foto selezionate"}</button></div>` : "";
      document.getElementById("media-del")?.addEventListener("click", async () => {
        if (!(await confirmBox("Eliminare definitivamente?"))) return;
        for (const p of picked) await authFetch(`/api/gym/media/${p}`, { method: "DELETE" });
        route();
      });
    });
  });
}

function viewGym(hash) {
  const parts = hash.split("?")[0].split("/").slice(2).map(decodeURIComponent);
  if (parts[0] === "session") return viewWorkout();
  if (parts[0] === "templates") return parts[1] ? viewTemplateEditor(parts[1]) : viewTemplates();
  if (parts[0] === "exercises") return parts[1] ? viewExercise(parts[1]) : viewExercises();
  if (parts[0] === "history") return parts[1] ? viewGymSession(parts[1]) : viewGymHistory();
  if (parts[0] === "body") return viewBody();
  return viewGymOverview();
}
registerView("#/gym", "gym", viewGym);

registerDashCard("gym_last", {
  title: "Ultimo allenamento in palestra", group: "Palestra",
  async load() {
    const { sessions } = await dget("/api/gym/sessions?limit=1");
    const s = sessions[0];
    if (!s) return dashEmpty("Nessun allenamento registrato");
    return `<a href="#/gym/history/${s.id}">${dashValue(esc(s.name), "", `${dateFmt.format(new Date(s.started_at))} · ${s.sets_done} serie${s.volume_kg ? ` · ${n0(s.volume_kg)} kg` : ""}${s.rpe ? ` · fatica ${n0(s.rpe)}/10` : ""}`)}</a>`;
  },
});
