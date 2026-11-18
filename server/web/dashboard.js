"use strict";
// ---------- dashboard (home) personalizzabile ----------
// Ogni tipo di card sa caricare i suoi dati da solo: se una fallisce, l'errore resta nella sua card.
// Le altre sezioni possono aggiungere tipi con registerDashCard (es. la Palestra).

const DASH_TYPES = {};
function registerDashCard(type, def) { DASH_TYPES[type] = def; }

const dash = { layout: null, edit: false, cache: new Map(), ctx: null };
// più card usano gli stessi dati: una sola richiesta per indirizzo a ogni disegno della pagina
const dget = (path) => {
  if (!dash.cache.has(path)) dash.cache.set(path, api(path));
  return dash.cache.get(path);
};
const dashValue = (value, unit = "", hint = "") =>
  `<div class="value">${value}${unit ? `<small>${unit}</small>` : ""}</div>${hint ? `<div class="hint">${hint}</div>` : ""}`;
const dashEmpty = (text) => `<div class="hint">${text}</div>`;
const daysAgo = (n) => addDays(keyOf(new Date()), -n);

registerDashCard("run_week", {
  title: "Km questa settimana", group: "Corsa",
  async load() {
    const s = await dget("/api/stats/summary?period=week&count=16");
    const cur = s.current.week, prev = s.buckets[s.buckets.length - 2];
    return dashValue(km(cur.distance_m), "km", `${cur.runs} ${cur.runs === 1 ? "corsa" : "corse"}${prev ? ` · scorsa ${km(prev.distance_m)} km` : ""}`);
  },
});
registerDashCard("run_month", {
  title: "Km questo mese", group: "Corsa",
  async load() {
    const s = await dget("/api/stats/summary?period=week&count=16");
    const cur = s.current.month;
    return dashValue(km(cur.distance_m), "km", `${cur.runs} corse · ${hours(cur.duration_s)} h`);
  },
});
registerDashCard("last_run", {
  title: "Ultima corsa", group: "Corsa",
  async load() {
    const r = (await dget("/api/runs?limit=1")).runs[0];
    if (!r) return dashEmpty("Nessuna corsa");
    return `<a href="#/run/${r.id}">${dashValue(km(r.distance_m), "km", `${dateFmt.format(new Date(r.start_time))} · ${pace(r.pace_s_per_km)} /km`)}</a>`;
  },
});
registerDashCard("volume", {
  title: "Km per settimana", group: "Corsa", size: "full",
  async load(item) {
    const weeks = (await dget("/api/stats/summary?period=week&count=16")).buckets;
    return { html: `<div class="chart dash-chart"><canvas id="dash-c-${item.id}"></canvas></div>`, after() {
      chart(`dash-c-${item.id}`, {
        type: "bar",
        data: { labels: weeks.map((b) => shortDate.format(new Date(b.period_start))),
                datasets: [{ data: weeks.map((b) => b.distance_m / 1000), backgroundColor: css("--accent"), borderRadius: 6, maxBarThickness: 34 }] },
        options: baseChartOptions({ plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
          title: (i) => `Settimana del ${i[0].label}`, label: (i) => `${km(weeks[i.dataIndex].distance_m)} km · ${weeks[i.dataIndex].runs} corse` } } } }),
      });
    } };
  },
});
registerDashCard("records", {
  title: "Record personali", group: "Corsa", size: "wide",
  async load() {
    const r = await dget("/api/stats/records");
    if (!r.best_efforts.length) return dashEmpty("Ancora nessun record");
    return `<div class="dash-list">${r.best_efforts.map((e) => `<a href="#/run/${e.run_id}"><span>${DIST_LABEL[e.distance_m] || `${e.distance_m} m`}</span>
      <b>${dur(e.time_s)}</b><span class="muted">${shortDate.format(new Date(e.date))}</span></a>`).join("")}</div>`;
  },
});
registerDashCard("last_activity", {
  title: "Ultima attività", group: "Attività",
  async load() {
    const a = (await dget(`/api/activities?start=${daysAgo(60)}`)).activities[0];
    if (!a) return dashEmpty("Nessuna attività negli ultimi 60 giorni");
    const t = actType(a.exercise_type);
    return `<a href="#/run/${a.id}">${dashValue(`${t.icon} ${hm(a.duration_s)}`, "", `${esc(a.title || t.label)} · ${dateFmt.format(new Date(a.start_time))}`)}</a>`;
  },
});
registerDashCard("active_week", {
  title: "Allenamento questa settimana", group: "Attività",
  async load() {
    const today = keyOf(new Date()), monday = weekStart(today);
    const list = (await dget(`/api/activities?start=${daysAgo(60)}`)).activities.filter((a) => a.local_start.slice(0, 10) >= monday);
    const total = list.reduce((x, a) => x + (a.duration_s || 0), 0);
    return dashValue(hm(total), "", `${list.length} ${list.length === 1 ? "sessione" : "sessioni"}`);
  },
});
registerDashCard("sleep_last", {
  title: "Ultima notte", group: "Sonno", needs: (c) => c.sleep,
  async load() {
    const s = (await dget("/api/sleep?naps=false&limit=1")).sleep[0];
    if (!s) return dashEmpty("Nessun dato sul sonno");
    return `<a href="#/sleep">${dashValue(hm(s.duration_min * 60), "", `${s.local_start.slice(11, 16)} → ${s.local_end.slice(11, 16)}${s.score ? ` · punteggio ${n0(s.score)}` : ""} · ${shortDate.format(new Date(`${s.night}T12:00`))}`)}</a>`;
  },
});
registerDashCard("sleep_avg", {
  title: "Sonno, media 7 notti", group: "Sonno", needs: (c) => c.sleep,
  async load() {
    const s = await dget("/api/sleep/summary?days=30");
    const a = s.avg_7.nights ? s.avg_7 : s.avg_30;
    if (!a.nights) return dashEmpty("Nessuna notte negli ultimi 30 giorni");
    return `<a href="#/sleep">${dashValue(hm(a.duration_min * 60), "", `${a.nights} notti · a letto ${a.bedtime} · sveglia ${a.wake_time}`)}</a>`;
  },
});
registerDashCard("food_today", {
  title: "Calorie di oggi", group: "Pasti",
  async load() {
    const days = (await dget("/api/meals/daily?days=7")).days, t = days[days.length - 1];
    return `<a href="#/food">${dashValue(n0(t.calories), "kcal", `P ${n0(t.protein)} g · C ${n0(t.carbs)} g · G ${n0(t.fat)} g · ${t.meals} ${t.meals === 1 ? "pasto" : "pasti"}`)}</a>`;
  },
});
registerDashCard("protein_week", {
  title: "Proteine, media 7 giorni", group: "Pasti",
  async load() {
    const days = (await dget("/api/meals/daily?days=7")).days.filter((d) => d.meals);
    if (!days.length) return dashEmpty("Nessun pasto negli ultimi 7 giorni");
    const avg = (k) => days.reduce((a, d) => a + d[k], 0) / days.length;
    return dashValue(n0(avg("protein")), "g", `${n0(avg("calories"))} kcal al giorno · ${days.length} giorni registrati`);
  },
});
registerDashCard("supplements_today", {
  title: "Integratori di oggi", group: "Pasti",
  async load() {
    const days = (await dget("/api/meals/daily?days=7")).days, t = days[days.length - 1];
    return t.supplements.length ? `<div class="chips">${t.supplements.map((s) => `<span class="chip">${esc(s.name)} ${qty(s.amount, s.unit)}</span>`).join("")}</div>`
      : dashEmpty("Nessun integratore registrato oggi");
  },
});
registerDashCard("metric", {
  title: "Metrica a scelta", group: "Altri dati", needs: (c) => c.metrics.length > 0, configurable: true,
  describe: "Una metrica di Altri dati (passi, FC nel sonno, HRV, peso…) con l'andamento",
  titleFor: (item, ctx) => ctx.metrics.find((m) => m.metric === (item.opts.metric || "steps"))?.label,
  async load(item) {
    const metric = item.opts.metric || "steps", days = Number(item.opts.days) || 14;
    const d = await dget(`/api/metrics/${encodeURIComponent(metric)}?start=${daysAgo(days - 1)}&end=${keyOf(new Date())}&aggregate=day`);
    if (!d.points.length) {
      const all = dash.ctx.metrics.find((m) => m.metric === metric);
      return `<a href="#/data/${encodeURIComponent(metric)}">${all ? dashValue(metricValue(all.last_value, all), all.unit, `ultimo valore: ${dataDay(all.last)}`) : dashEmpty("Nessun valore")}</a>`;
    }
    const last = d.points[d.points.length - 1];
    return { html: `<a href="#/data/${encodeURIComponent(metric)}">${dashValue(metricValue(last.v, d), d.unit, `${dataDay(last.t)} · media ${metricValue(d.stats.avg, d)} in ${days} g`)}</a>
      <div class="dash-spark"><canvas id="dash-c-${item.id}"></canvas></div>`, after() {
      const isSum = d.fn === "sum";
      chart(`dash-c-${item.id}`, {
        type: isSum ? "bar" : "line",
        data: { labels: d.points.map((p) => dataDay(p.t)), datasets: [{ data: d.points.map((p) => p.v), borderColor: css("--accent"),
                backgroundColor: isSum ? css("--accent") : "transparent", borderWidth: 2, pointRadius: 0, tension: 0.3, borderRadius: 3 }] },
        options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { display: false }, tooltip: { displayColors: false,
                   callbacks: { label: (i) => `${metricValue(i.raw, d)} ${d.unit}` } } },
                   scales: { x: { display: false }, y: { display: false, beginAtZero: isSum } } },
      });
    } };
  },
});
registerDashCard("coach", {
  title: "Report del coach", group: "Assistente", size: "full", ownHeader: true,
  async load() { return { html: `<div class="coach-slot"></div>`, after($body) { mountCoachCard($body.querySelector(".coach-slot"), { compact: true }); } }; },
});
registerDashCard("nutrition_report", {
  title: "Report dell'alimentazione", group: "Pasti", size: "full", ownHeader: true,
  async load() { return { html: `<div class="coach-slot"></div>`, after($body) { mountNutritionReport($body.querySelector(".coach-slot"), { compact: true }); } }; },
});
registerDashCard("assistant", {
  title: "Chiedi all'Assistente IA", group: "Assistente", size: "wide",
  async load() {
    return { html: `<form class="ask dash-ask"><input class="field" placeholder="Es. come è andata la settimana?" aria-label="Domanda"><button class="btn primary">Chiedi</button></form>`,
      after($body) {
        $body.querySelector("form").addEventListener("submit", (e) => {
          e.preventDefault();
          const $in = e.target.querySelector("input");
          const text = $in.value.trim();
          $in.value = "";
          openAiDock(text);
        });
      } };
  },
});

const DASH_DEFAULT = [
  { id: "d1", type: "run_week" }, { id: "d2", type: "active_week" }, { id: "d3", type: "sleep_last" }, { id: "d4", type: "food_today" },
  { id: "d5", type: "metric", opts: { metric: "steps", days: 14 } }, { id: "d6", type: "metric", opts: { metric: "sleeping_hr", days: 30 } },
  { id: "d13", type: "readiness" }, { id: "d14", type: "nutrition_goals" },
  { id: "d7", type: "last_activity" }, { id: "d8", type: "protein_week" },
  { id: "d9", type: "coach" }, { id: "d10", type: "volume" }, { id: "d11", type: "records" }, { id: "d12", type: "assistant" },
];
const dashUid = () => `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const dashAvailable = (type) => { const d = DASH_TYPES[type]; return !!d && (!d.needs || d.needs(dash.ctx)); };
const dashNormalize = (layout) => layout.filter((c) => DASH_TYPES[c.type]).map((c) => ({
  id: c.id || dashUid(), type: c.type, title: c.title || null, size: c.size || DASH_TYPES[c.type].size || "normal", opts: c.opts || {} }));
function dashTitle(item) {
  const def = DASH_TYPES[item.type];
  return item.title || (def.titleFor && def.titleFor(item, dash.ctx)) || def.title;
}

async function dashSave() {
  try { await sendJson("PUT", "/api/dashboard", { layout: dash.layout }); }
  catch (e) { alertBox("Dashboard non salvata", e.message); }
}
async function dashChange(fn) { fn(); await dashSave(); route(); }

// piccola finestra con contenuto libero; onMount riceve il riquadro e la funzione per chiuderla
function dashDialog(title, html, onMount) {
  const box = document.createElement("div");
  box.className = "modal-bg";
  box.innerHTML = `<div class="card modal dash-modal"><b>${esc(title)}</b>${html}</div>`;
  const close = () => box.remove();
  box.addEventListener("click", (e) => { if (e.target === box) close(); });
  document.body.appendChild(box);
  onMount(box, close);
}

function dashAddDialog() {
  const groups = new Map();
  for (const [type, def] of Object.entries(DASH_TYPES)) {
    if (!dashAvailable(type)) continue;
    (groups.get(def.group) || groups.set(def.group, []).get(def.group)).push([type, def]);
  }
  dashDialog("Aggiungi una card", `<div class="dash-catalog">${[...groups].map(([g, list]) => `
      <div class="muted">${esc(g)}</div>${list.map(([type, def]) => `<button class="btn" data-type="${type}">${esc(def.title)}${def.describe ? `<small>${esc(def.describe)}</small>` : ""}</button>`).join("")}`).join("")}</div>
    <div class="actions"><button class="btn" data-close>Chiudi</button></div>`, (box, close) => {
    box.querySelector("[data-close]").onclick = close;
    box.querySelectorAll("[data-type]").forEach((b) => b.addEventListener("click", () => {
      close();
      const item = dashNormalize([{ id: dashUid(), type: b.dataset.type }])[0];
      if (DASH_TYPES[item.type].configurable) dashConfigDialog(item, true);
      else dashChange(() => dash.layout.push(item));
    }));
  });
}

function dashConfigDialog(item, isNew = false) {
  const metrics = dash.ctx.metrics;
  dashDialog("Impostazioni della card", `
    <label class="dash-field">Metrica<select class="field" name="metric">${metrics.map((m) => `<option value="${esc(m.metric)}"${m.metric === (item.opts.metric || "steps") ? " selected" : ""}>${esc(m.category)} · ${esc(m.label)}</option>`).join("")}</select></label>
    <label class="dash-field">Periodo<select class="field" name="days">${[7, 14, 30, 90].map((n) => `<option value="${n}"${n === (Number(item.opts.days) || 14) ? " selected" : ""}>${n} giorni</option>`).join("")}</select></label>
    <div class="actions"><button class="btn" data-close>Annulla</button><button class="btn primary" data-ok>${isNew ? "Aggiungi" : "Salva"}</button></div>`, (box, close) => {
    box.querySelector("[data-close]").onclick = close;
    box.querySelector("[data-ok]").onclick = () => {
      close();
      dashChange(() => {
        item.opts = { metric: box.querySelector("[name=metric]").value, days: Number(box.querySelector("[name=days]").value) };
        if (isNew) dash.layout.push(item);
      });
    };
  });
}

function dashRenameDialog(item) {
  dashDialog("Rinomina la card", `
    <input class="field" name="title" maxlength="60" value="${esc(item.title || "")}" placeholder="${esc(DASH_TYPES[item.type].title)}">
    <p class="muted">Lascia vuoto per tornare al titolo originale.</p>
    <div class="actions"><button class="btn" data-close>Annulla</button><button class="btn primary" data-ok>Salva</button></div>`, (box, close) => {
    const input = box.querySelector("input");
    input.focus();
    const ok = () => { close(); dashChange(() => { item.title = input.value.trim() || null; }); };
    box.querySelector("[data-close]").onclick = close;
    box.querySelector("[data-ok]").onclick = ok;
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") ok(); });
  });
}

const DASH_SIZES = ["normal", "wide", "full"];
const DASH_SIZE_LABEL = { normal: "stretta", wide: "media", full: "larga" };

async function viewDashboard() {
  dash.cache = new Map();
  const [saved, metrics, sleep] = await Promise.all([
    api("/api/dashboard"), api("/api/metrics").catch(rethrowStale(() => ({ metrics: [] }))),
    api("/api/sleep?limit=1").catch(rethrowStale(() => ({ sleep: [] }))),
  ]);
  dash.ctx = { metrics: metrics.metrics, sleep: sleep.sleep.length > 0 };
  dash.layout = dashNormalize(saved.layout || DASH_DEFAULT);
  const shown = dash.edit ? dash.layout : dash.layout.filter((c) => dashAvailable(c.type));

  $view.innerHTML = `
    <div class="act-top">
      <h1>Dashboard</h1>
      <div class="act-tools">
        ${dash.edit ? `<button class="btn" id="dash-add">＋ Aggiungi card</button><button class="btn" id="dash-reset">Ripristina predefinita</button>` : ""}
        <button class="btn${dash.edit ? " primary" : ""}" id="dash-edit">${dash.edit ? "Fine" : "Modifica"}</button>
      </div>
    </div>
    ${dash.edit ? `<p class="sub">Trascina le card per riordinarle, oppure usa le frecce. Le modifiche si salvano subito e valgono su tutti i dispositivi.</p>` : ""}
    <div class="dash-grid${dash.edit ? " editing" : ""}">${shown.map((item) => {
      const def = DASH_TYPES[item.type];
      const off = !dashAvailable(item.type);
      return `<section class="card kpi dash-card size-${item.size}${off ? " off" : ""}" data-id="${item.id}" ${dash.edit ? 'draggable="true"' : ""}>
        ${dash.edit ? `<div class="dash-tools">
          <button class="btn ghost small" data-act="up" title="Sposta prima">←</button>
          <button class="btn ghost small" data-act="down" title="Sposta dopo">→</button>
          <button class="btn ghost small" data-act="size" title="Larghezza: ${DASH_SIZE_LABEL[item.size]}">⇔</button>
          <button class="btn ghost small" data-act="rename" title="Rinomina">✎</button>
          ${def.configurable ? `<button class="btn ghost small" data-act="config" title="Impostazioni">⚙</button>` : ""}
          <button class="btn ghost small" data-act="remove" title="Togli">✕</button></div>` : ""}
        ${def.ownHeader && !item.title ? "" : `<div class="label">${esc(dashTitle(item))}</div>`}
        <div class="dash-body">${off ? dashEmpty("Dati non ancora disponibili") : `<div class="hint">Caricamento…</div>`}</div>
      </section>`;
    }).join("") || `<div class="card empty">Nessuna card. Premi Modifica e poi Aggiungi card.</div>`}</div>`;

  document.getElementById("dash-edit").onclick = () => { dash.edit = !dash.edit; route(); };
  document.getElementById("dash-add")?.addEventListener("click", dashAddDialog);
  document.getElementById("dash-reset")?.addEventListener("click", async () => {
    if (!(await modal({ title: "Ripristinare la dashboard predefinita?", html: "Le card aggiunte, tolte o rinominate tornano come all'inizio.", ok: "Ripristina" }))) return;
    try { await authFetch("/api/dashboard", { method: "DELETE" }); } catch (e) { alertBox("Errore", e.message); }
    route();
  });

  const seq = routeSeq;
  for (const item of shown) {
    const $card = $view.querySelector(`[data-id="${item.id}"]`), $body = $card.querySelector(".dash-body");
    if (dashAvailable(item.type)) {
      Promise.resolve().then(() => DASH_TYPES[item.type].load(item)).then((out) => {
        if (seq !== routeSeq) return;                         // nel frattempo è cambiata pagina
        $body.innerHTML = typeof out === "string" ? out : out.html;
        if (out.after) out.after($body);
      }).catch((e) => { if (seq === routeSeq && !(e instanceof StaleRoute)) $body.innerHTML = `<div class="hint err">Non caricata: ${esc(e.message)}</div>`; });
    }
    if (!dash.edit) continue;
    const index = () => dash.layout.findIndex((c) => c.id === item.id);
    const move = (delta) => dashChange(() => {
      const i = index(), j = i + delta;
      if (j < 0 || j >= dash.layout.length) return;
      [dash.layout[i], dash.layout[j]] = [dash.layout[j], dash.layout[i]];
    });
    const acts = {
      up: () => move(-1), down: () => move(1),
      size: () => dashChange(() => { item.size = DASH_SIZES[(DASH_SIZES.indexOf(item.size) + 1) % DASH_SIZES.length]; }),
      rename: () => dashRenameDialog(item), config: () => dashConfigDialog(item),
      remove: () => dashChange(() => dash.layout.splice(index(), 1)),
    };
    $card.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); acts[b.dataset.act](); }));
    $card.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", item.id); e.dataTransfer.effectAllowed = "move"; $card.classList.add("dragging"); });
    $card.addEventListener("dragend", () => $card.classList.remove("dragging"));
    $card.addEventListener("dragover", (e) => { e.preventDefault(); $card.classList.add("drop"); });
    $card.addEventListener("dragleave", () => $card.classList.remove("drop"));
    $card.addEventListener("drop", (e) => {
      e.preventDefault();
      const from = dash.layout.findIndex((c) => c.id === e.dataTransfer.getData("text/plain")), to = index();
      if (from < 0 || from === to) { $card.classList.remove("drop"); return; }
      dashChange(() => { const [moved] = dash.layout.splice(from, 1); dash.layout.splice(to, 0, moved); });
    });
  }
}
// se la pagina è cambiata, l'errore StaleRoute deve fermare la vista; gli altri errori diventano un valore vuoto
const rethrowStale = (fallback) => (e) => { if (e instanceof StaleRoute) throw e; return fallback(); };

registerView("#/home", "home", viewDashboard);
homeRoute = "#/home";

registerDashCard("nutrition_score", {
  title: "Punteggio alimentazione", group: "Pasti",
  async load() {
    const d = await dget("/api/food/score?weeks=4");
    const w = [...d.weeks].reverse().find((x) => x.total != null);
    if (!w) return `<a href="#/food/stats">${dashEmpty(`Serve una settimana con ${d.min_days} giorni registrati`)}</a>`;
    return `<a href="#/food/stats">${dashValue(`<span style="color:var(${w.total >= 75 ? "--z2" : w.total >= 50 ? "--z3" : "--z5"})">${w.total}</span>`, "/100",
      `sano ${w.health.score} · obiettivo ${w.goal.score ?? "–"} · settimana del ${esc(w.label)}${w.current ? " (in corso)" : ""}`)}</a>`;
  },
});
