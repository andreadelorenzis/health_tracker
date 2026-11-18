"use strict";
// ---------- I miei pasti: pasti salvati, alimenti e integratori del catalogo, registrazione con un tocco ----------
const SAVED_TABS = [["meals", "Pasti salvati"], ["foods", "Alimenti"], ["supplements", "Integratori"]];
const PER100 = [["calories", "kcal"], ["protein", "P"], ["carbs", "C"], ["fat", "G"], ["fiber", "Fibre"]];

// grammi di un'unità: g/ml/mg dal nome, le altre dalle note del catalogo («1 capsula ≈ 1 g»), come saved.grams_per_unit
function unitGrams(unit, notes) {
  const u = (unit || "g").trim().toLowerCase();
  if (u === "g" || u === "ml") return 1;
  if (u === "mg") return 0.001;
  if (u === "mcg" || u === "µg" || u === "microgrammi") return 0.000001;
  const m = /1\s*[^\d≈=]*?(?:≈|=|~)\s*(\d+(?:[.,]\d+)?)\s*(mg|g)\b/i.exec(notes || "");
  if (!m) return 0;
  const v = Number(m[1].replace(",", "."));
  return m[2].toLowerCase() === "mg" ? v / 1000 : v;
}

// risultato della ricerca (catalogo o DB) → voce di un pasto salvato
function rowToItem(r) {
  const isCat = r.source === "catalog", unit = isCat ? (r.default_unit || "g") : "g";
  const amount = isCat && r.default_amount ? r.default_amount : unit === "g" ? 100 : 1;
  const gpu = unitGrams(unit, r.notes);
  return {
    kind: r.kind === "supplement" ? "supplement" : "food", source: r.source || "db", ref_id: r.id ?? null,
    name: r.name, brand: r.brand || null, amount, unit, amount_g: amount * gpu, estimated_amount: false, g_per_unit: gpu,
    food_group: r.food_group || "",
    ...Object.fromEntries(MACROS.map((m) => [`base_${m}_100g`, Number(r[`${m}_100g`]) || 0])),
  };
}
const setAmount = (it, amount) => {
  it.amount = Math.max(0, amount);
  it.amount_g = it.unit === "g" ? it.amount : it.amount * (it.g_per_unit || 0);
  if (it.unit === "g") it.estimated_amount = false;
};
const itemsSummary = (items) => items.map((i) => `${i.name} ${qty(i.amount, i.unit)}`).join(" · ");

/** Dove registrare: tipo, giorno, ora e quantità o porzione. Risolve con il corpo della richiesta o null. */
function logDialog({ title, mealType, amount, unit, factor }) {
  return new Promise((resolve) => {
    const box = document.createElement("div");
    box.className = "modal-bg";
    const today = localInputValue().slice(0, 10);
    box.innerHTML = `<form class="card modal log-form">
      <b>${esc(title)}</b>
      <label>Pasto <select class="field" name="meal_type">
        ${MEAL_TYPES.map((t) => `<option value="${t}"${t === (mealType || guessMealType()) ? " selected" : ""}>${t}</option>`).join("")}
      </select></label>
      <label>Giorno <input class="field" type="date" name="day" value="${today}" required></label>
      <label>Ora <input class="field" type="time" name="time"></label>
      <p class="muted draft-note" style="margin:0">Senza ora: l'orario tipico del pasto, o adesso se è il pasto di quest'ora. Se quel giorno c'è già un pasto dello stesso tipo, si aggiunge a quello.</p>
      ${amount !== undefined ? `<label>Quantità <span class="qty-in"><input class="field" type="number" name="amount" min="0" step="any" value="${amount || ""}" required> ${esc(unit || "")}</span></label>` : ""}
      ${factor ? `<label>Porzione <select class="field" name="factor">
        ${[[0.5, "metà"], [1, "normale"], [1.5, "una volta e mezza"], [2, "doppia"]].map(([v, l]) => `<option value="${v}"${v === 1 ? " selected" : ""}>${l}</option>`).join("")}
      </select></label>` : ""}
      <div class="actions"><button type="button" class="btn">Annulla</button><button class="btn primary">Registra</button></div>
    </form>`;
    const $f = box.querySelector("form");
    const done = (v) => { box.remove(); resolve(v); };
    box.querySelector("button[type=button]").onclick = () => done(null);
    $f.onsubmit = (e) => {
      e.preventDefault();
      const body = { day: $f.day.value || null, meal_type: $f.meal_type.value, time: $f.time.value || null };
      if ($f.amount) body.amount = Number($f.amount.value) || null;
      if ($f.factor) body.factor = Number($f.factor.value) || 1;
      done(body);
    };
    document.body.appendChild(box);
    $f.meal_type.focus();
  });
}

async function logAndReport(path, body, what) {
  const out = await (await postJson(path, body)).json();
  const at = new Date(out.meal.eaten_at);
  toast(`✓ ${what}: ${out.created ? "nuovo pasto" : "aggiunto al pasto"} ${out.meal.meal_type}, ${shortDate.format(at)} ${timeFmt.format(at)}`);
}

// ---------- pagina ----------
async function viewFoodSaved(h) {
  const sub = (h.split("/")[3] || "").split("?")[0];
  const tab = SAVED_TABS.some(([k]) => k === sub) ? sub : "meals";
  const [cfg, saved, catalog] = await Promise.all([api("/api/config"), api("/api/food/saved"), api("/api/food/catalog")]);
  $view.innerHTML = `${foodHeader("saved", "Pasti, alimenti e integratori che ripeti spesso: si registrano con un tocco, senza IA, scegliendo pasto e giorno. L'assistente li può usare allo stesso modo.")}
    <div class="seg saved-tabs" role="tablist">${SAVED_TABS.map(([k, l]) => `<a role="tab" href="#/food/saved/${k}" aria-pressed="${k === tab}">${l}</a>`).join("")}</div>
    <div id="saved-body"></div>`;
  const $body = document.getElementById("saved-body");
  if (tab === "meals") renderSavedMeals($body, saved.meals, cfg);
  else renderCatalogTab($body, catalog.items, tab === "supplements" ? "supplement" : "food");
}

// ---------- pasti salvati ----------
function renderSavedMeals($body, meals, cfg) {
  $body.innerHTML = `<div class="card">
      <div class="saved-head"><h2>Pasti salvati</h2><button class="btn primary small" id="new-saved">+ Nuovo pasto</button></div>
      <div id="saved-editor"></div>
      ${meals.length ? meals.map((m) => `<div class="saved-item" data-id="${m.id}">
        <div class="meal-head">
          <b>${esc(m.name)}</b>${m.meal_type ? ` <span class="tag">${esc(m.meal_type)}</span>` : ""}
          <span class="kcal">${n0(m.totals.calories)} kcal</span>
          <button class="btn primary small" data-log="${m.id}">Registra</button>
          <button class="btn ghost small" data-edit="${m.id}" title="Modifica">✏️</button>
          <button class="btn ghost small" data-del="${m.id}" title="Elimina">🗑</button>
        </div>
        <div class="meal-text">${esc(itemsSummary(m.items))}</div>
        <div class="muted saved-meta">P ${n0(m.totals.protein)} g · C ${n0(m.totals.carbs)} g · G ${n0(m.totals.fat)} g · fibre ${n0(m.totals.fiber)} g${m.use_count ? ` · usato ${m.use_count} ${m.use_count === 1 ? "volta" : "volte"}` : ""}</div>
      </div>`).join("") : `<p class="muted">Nessun pasto salvato. Creane uno con <b>+ Nuovo pasto</b>, oppure salva un pasto dello storico con ☆ nel <a href="#/food">Registro</a>.</p>`}
    </div>`;
  const byId = new Map(meals.map((m) => [m.id, m]));
  document.getElementById("new-saved").onclick = () => openSavedEditor(document.getElementById("saved-editor"), null, cfg);
  $body.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => openSavedEditor(document.getElementById("saved-editor"), byId.get(Number(b.dataset.edit)), cfg));
  $body.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
    if (!(await confirmBox(`Eliminare «${byId.get(Number(b.dataset.del)).name}»?`))) return;
    try { await authFetch(`/api/food/saved/${b.dataset.del}`, { method: "DELETE" }); await route(true); }
    catch (e) { alertBox("Errore", e.message); }
  });
  $body.querySelectorAll("[data-log]").forEach((b) => b.onclick = async () => {
    const m = byId.get(Number(b.dataset.log));
    const where = await logDialog({ title: `Registra «${m.name}»`, mealType: m.meal_type, factor: true });
    if (!where) return;
    try { await logAndReport(`/api/food/saved/${m.id}/apply`, where, m.name); await route(true); }
    catch (e) { alertBox("Registrazione non riuscita", e.message); }
  });
}

function openSavedEditor($ed, meal, cfg) {
  const ed = { name: meal?.name || "", meal_type: meal?.meal_type || "", items: (meal?.items || []).map(draftItem), results: [] };
  document.getElementById("new-saved").disabled = true;
  const close = () => { $ed.innerHTML = ""; document.getElementById("new-saved").disabled = false; };

  const render = () => {
    const tot = Object.fromEntries(MACROS.map((m) => [m, ed.items.reduce((a, it) => a + itemValue(it, m), 0)]));
    $ed.innerHTML = `<form class="saved-edit">
      <b>${meal ? "Modifica pasto salvato" : "Nuovo pasto salvato"}</b>
      <div class="food-controls" style="margin-top:8px">
        <input class="field wide" name="name" placeholder="Nome (es. Colazione solita)" value="${esc(ed.name)}" required maxlength="120">
        <select class="field" name="meal_type"><option value="">(nessun tipo)</option>
          ${MEAL_TYPES.map((t) => `<option value="${t}"${t === ed.meal_type ? " selected" : ""}>${t}</option>`).join("")}</select>
      </div>
      <div class="table-wrap" style="margin:8px 0 0"><table class="items">
        <thead><tr><th>Alimento</th><th>Quantità</th><th>kcal</th><th></th></tr></thead>
        <tbody>${ed.items.map((it, i) => `<tr>
          <td>${esc(it.name)}${it.brand ? ` <span class="muted">· ${esc(it.brand)}</span>` : ""}${it.kind === "supplement" ? ' <span class="tag">integratore</span>' : ""}</td>
          <td><input class="field" type="number" min="0" step="any" value="${it.amount}" data-amount="${i}"> ${esc(it.unit)}</td>
          <td>${n0(itemValue(it, "calories"))}</td>
          <td><button type="button" class="btn ghost small" data-remove="${i}" title="Togli">✕</button></td></tr>`).join("")
          || `<tr><td colspan="4" class="muted">Aggiungi le voci qui sotto: cercale una alla volta o descrivile con una frase.</td></tr>`}</tbody>
        ${ed.items.length ? `<tfoot><tr><td>Totale</td><td></td><td>${n0(tot.calories)}</td><td></td></tr></tfoot>` : ""}
      </table></div>
      <div class="add-row">
        <input class="field" name="q" placeholder="Cerca un alimento (es. yogurt greco) o scrivi una frase con le quantità">
        <button type="button" class="btn" data-search>Cerca</button>
        <button type="button" class="btn" data-ai title="Descrivi le voci con una frase: l'IA le trova e calcola le quantità"${cfg.food_enabled ? "" : " disabled"}>✨ Frase</button>
      </div>
      <div class="steps" hidden></div>
      ${ed.results.length ? `<div class="search-results">${ed.results.map((r, i) => `<button type="button" class="btn ghost" data-pick="${i}">
        <b>${esc(r.name)}</b>${r.brand ? ` · ${esc(r.brand)}` : ""} <span class="muted">${r.source === "catalog" ? "catalogo · " : ""}${n0(r.calories_100g)} kcal/100 g · P ${n1(r.protein_100g)}</span></button>`).join("")}</div>` : ""}
      <div class="actions"><button type="button" class="btn" data-cancel>Annulla</button><button class="btn primary">Salva</button></div>
    </form>`;
    const $f = $ed.querySelector("form");
    const keep = () => { ed.name = $f.elements["name"].value; ed.meal_type = $f.meal_type.value; };
    $f.querySelectorAll("[data-amount]").forEach((inp) => inp.onchange = () => { keep(); setAmount(ed.items[inp.dataset.amount], Number(inp.value) || 0); render(); });
    $f.querySelectorAll("[data-remove]").forEach((b) => b.onclick = () => { keep(); ed.items.splice(Number(b.dataset.remove), 1); render(); });
    $f.querySelectorAll("[data-pick]").forEach((b) => b.onclick = () => { keep(); ed.items.push(rowToItem(ed.results[b.dataset.pick])); ed.results = []; render(); });
    $f.querySelector("[data-cancel]").onclick = close;
    $f.querySelector("[data-search]").onclick = () => search($f);
    $f.querySelector("[data-ai]").onclick = () => analyze($f);
    $f.q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); search($f); } });
    $f.onsubmit = (e) => { e.preventDefault(); keep(); save($f); };
  };

  async function search($f) {
    const q = $f.q.value.trim();
    if (q.length < 2) { $f.q.focus(); return; }
    ed.name = $f.elements["name"].value; ed.meal_type = $f.meal_type.value;
    const $btn = $f.querySelector("[data-search]");
    $btn.disabled = true;
    try {
      const r = await (await authFetch(`/api/food/search?q=${encodeURIComponent(q)}`)).json();
      ed.results = r.results.slice(0, 10);
      if (!ed.results.length) toast("Nessun risultato", false);
      render();
      $ed.querySelector("[name=q]").value = q;
    } catch (e) { $btn.disabled = false; alertBox("Ricerca non riuscita", e.message); }
  }

  async function analyze($f) {
    const text = $f.q.value.trim();
    if (text.length < 3) { $f.q.focus(); return; }
    ed.name = $f.elements["name"].value; ed.meal_type = $f.meal_type.value;
    const $steps = $f.querySelector(".steps"), $btn = $f.querySelector("[data-ai]");
    $btn.disabled = true; $steps.hidden = false; $steps.innerHTML = ""; $steps.classList.add("running");
    let found = null, failed = null;
    try {
      await readNdjson(await postJson("/api/food/analyze", { query: text }), (ev) => {
        if (ev.type === "step") addStep($steps, ev);
        else if (ev.type === "error") failed = ev.detail;
        else if (ev.type === "result") found = ev.foods;
      });
    } catch (e) { failed = e.message; }
    if (found && found.length) { ed.items.push(...found.map(draftItem)); render(); }
    else {
      $steps.classList.remove("running");
      addStep($steps, { icon: "❌", text: failed || "Nessun alimento riconosciuto", level: "error" });
      $btn.disabled = false;
    }
  }

  async function save($f) {
    if (!ed.items.length) { alertBox("Pasto vuoto", "Aggiungi almeno una voce."); return; }
    const body = { name: ed.name.trim(), meal_type: ed.meal_type || null, items: ed.items.map(({ g_per_unit, ...it }) => it) };
    $f.querySelector(".primary").disabled = true;
    try {
      if (meal) await sendJson("PATCH", `/api/food/saved/${meal.id}`, body);
      else await postJson("/api/food/saved", body);
      await route(true);
    } catch (e) { $f.querySelector(".primary").disabled = false; alertBox("Salvataggio non riuscito", e.message); }
  }

  render();
  $ed.querySelector("[name=name]").focus();
}

// ---------- catalogo: alimenti e integratori ----------
function renderCatalogTab($body, items, kind) {
  const list = items.filter((c) => c.kind === kind);
  const supp = kind === "supplement";
  $body.innerHTML = `<div class="card">
    <div class="saved-head"><h2>${supp ? "Integratori" : "Alimenti abituali"}</h2><button class="btn primary small" id="new-cat">+ Aggiungi</button></div>
    <p class="muted" style="margin-top:0">${supp
      ? "Ogni integratore ha nome, unità e dose fissi: registrandolo (qui, dal Registro o con l'assistente) si usa sempre la stessa dose, così le analisi restano coerenti. L'IA dei pasti li cerca per primi."
      : "Alimenti che mangi spesso, con i valori giusti per 100 g: l'IA dei pasti li cerca prima del database, e li puoi registrare con un tocco."}</p>
    ${list.length ? `<div class="table-wrap" style="margin:0"><table class="items">
      <thead><tr><th>Nome</th><th>${supp ? "Dose" : "Porzione"}</th>${PER100.map(([, l]) => `<th class="hide-sm">${l}</th>`).join("")}<th></th></tr></thead>
      <tbody>${list.map((c) => `<tr>
        <td>${esc(c.name)}${c.aliases ? `<br><span class="muted" style="font-size:.8rem">${esc(c.aliases)}</span>` : ""}${c.notes ? `<br><span class="muted" style="font-size:.8rem">${esc(c.notes)}</span>` : ""}</td>
        <td>${c.default_amount ? esc(doseLabel(c)) : `<span class="muted">${esc(c.default_unit)}</span>`}</td>
        ${PER100.map(([m]) => `<td class="hide-sm">${m === "calories" ? n0(c[`${m}_100g`]) : n1(c[`${m}_100g`])}</td>`).join("")}
        <td class="acts"><button class="btn primary small" data-log="${c.id}">Registra</button>
          <button class="btn ghost small" data-edit="${c.id}" title="Modifica">✏️</button>
          <button class="btn ghost small" data-del="${c.id}" title="Elimina">✕</button></td></tr>`).join("")}</tbody>
    </table></div>` : `<p class="muted">Ancora nessuno: aggiungilo con <b>+ Aggiungi</b>.</p>`}
  </div>`;
  const byId = new Map(list.map((c) => [c.id, c]));
  document.getElementById("new-cat").onclick = () => catalogDialog(null, kind);
  $body.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => catalogDialog(byId.get(Number(b.dataset.edit)), kind));
  $body.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
    if (!(await confirmBox(`Eliminare «${byId.get(Number(b.dataset.del)).name}» dal catalogo?`))) return;
    try { await authFetch(`/api/food/catalog/${b.dataset.del}`, { method: "DELETE" }); await route(true); }
    catch (e) { alertBox("Errore", e.message); }
  });
  $body.querySelectorAll("[data-log]").forEach((b) => b.onclick = async () => {
    const c = byId.get(Number(b.dataset.log));
    const def = c.default_amount || (c.default_unit === "g" ? 100 : "");
    const where = await logDialog({ title: `Registra ${c.name}`, amount: def, unit: c.default_unit });
    if (!where) return;
    try { await logAndReport(`/api/food/catalog/${c.id}/apply`, where, c.name); await route(true); }
    catch (e) { alertBox("Registrazione non riuscita", e.message); }
  });
}

function catalogDialog(item, kind) {
  const supp = kind === "supplement", v = (k, d = "") => esc(item ? item[k] ?? d : d);
  const box = document.createElement("div");
  box.className = "modal-bg";
  box.innerHTML = `<form class="card modal catalog-dialog">
    <b>${item ? `Modifica «${esc(item.name)}»` : supp ? "Nuovo integratore" : "Nuovo alimento"}</b>
    <label>Nome <input class="field" name="name" required maxlength="200" value="${v("name")}" placeholder="${supp ? "es. Omega 3" : "es. Pane integrale del forno"}"></label>
    <label>Alias <input class="field" name="aliases" value="${v("aliases")}" placeholder="altri nomi, separati da virgola"></label>
    <div class="catalog-row">
      <label>Unità <input class="field" name="default_unit" required value="${v("default_unit", supp ? "capsule" : "g")}" placeholder="g, mg, capsule, UI…"></label>
      <label>${supp ? "Dose fissa" : "Porzione abituale"} <input class="field" name="default_amount" type="number" step="any" min="0" value="${item && item.default_amount ? item.default_amount : ""}" placeholder="${supp ? "es. 2" : "es. 50"}"></label>
    </div>
    <div class="catalog-row">${PER100.map(([m, l]) => `<label>${l}/100 g <input class="field" name="${m}_100g" type="number" step="any" min="0" value="${item ? item[`${m}_100g`] || "" : ""}"></label>`).join("")}</div>
    <label>Note <input class="field" name="notes" value="${v("notes")}" placeholder="conversioni, es. 1 capsula ≈ 1 g"></label>
    ${supp ? `<p class="muted draft-note" style="margin:0">Per le capsule scrivi nelle note quanto pesa una unità («1 capsula ≈ 1 g»): serve a calcolare i valori.</p>` : ""}
    <div class="actions"><button type="button" class="btn">Annulla</button><button class="btn primary">Salva</button></div>
  </form>`;
  const $f = box.querySelector("form");
  box.querySelector("button[type=button]").onclick = () => box.remove();
  $f.onsubmit = async (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData($f));
    for (const k of ["default_amount", ...PER100.map(([m]) => `${m}_100g`)]) data[k] = Number(data[k]) || 0;
    data.kind = kind;
    $f.querySelector(".primary").disabled = true;
    try {
      if (item) await sendJson("PATCH", `/api/food/catalog/${item.id}`, data);
      else await postJson("/api/food/catalog", data);
      box.remove();
      await route(true);
    } catch (err) { $f.querySelector(".primary").disabled = false; alertBox("Errore", err.message); }
  };
  document.body.appendChild(box);
  $f.elements["name"].focus();
}
