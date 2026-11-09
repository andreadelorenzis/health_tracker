"use strict";

// ---------- utilità ----------
const $view = document.getElementById("view");
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
// se nel frattempo è cambiata pagina, la vista vecchia non deve sovrascrivere quella nuova
let routeSeq = 0;
class StaleRoute extends Error {}
const api = async (path) => {
  const seq = routeSeq;
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  const data = await r.json();
  if (seq !== routeSeq) throw new StaleRoute();
  return data;
};
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const km = (m) => (m == null ? "–" : (m / 1000).toFixed(m >= 100000 ? 0 : 2));
function dur(s) {
  if (s == null) return "–";
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
}
const pace = (s) => (s == null || !isFinite(s) ? "–" : dur(s));
const hours = (s) => (s / 3600).toFixed(1);
const dateFmt = new Intl.DateTimeFormat("it-IT", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
const timeFmt = new Intl.DateTimeFormat("it-IT", { hour: "2-digit", minute: "2-digit" });
const shortDate = new Intl.DateTimeFormat("it-IT", { day: "numeric", month: "short" });
const monthFmt = new Intl.DateTimeFormat("it-IT", { month: "short", year: "2-digit" });
const DIST_LABEL = { 1000: "1 km", 5000: "5 km", 10000: "10 km", 21097: "Mezza" };

let charts = [];
let map = null;
function cleanup() {
  charts.forEach((c) => c.destroy());
  charts = [];
  if (map) { map.remove(); map = null; }
}

function baseChartOptions(extra = {}) {
  const grid = css("--grid"), muted = css("--muted");
  return {
    responsive: true, maintainAspectRatio: false, animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: { legend: { display: false }, tooltip: { displayColors: false } },
    scales: {
      x: { grid: { display: false }, ticks: { color: muted, maxRotation: 0, autoSkipPadding: 12 } },
      y: { grid: { color: grid }, ticks: { color: muted }, border: { display: false } },
    },
    ...extra,
  };
}
function chart(id, config) {
  const c = new Chart(document.getElementById(id), config);
  charts.push(c);
  return c;
}

function kpi(label, value, unit = "", hint = "") {
  return `<div class="card kpi"><div class="label">${label}</div>
    <div class="value">${value}${unit ? `<small>${unit}</small>` : ""}</div>
    ${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
}

function emptyState() {
  return `<div class="card empty">
    <h1>Nessuna corsa ancora</h1>
    <p>Importa lo storico dall'export di Samsung Health:</p>
    <p><code>docker compose exec server python -m app.importers.samsung_export /data/export.zip</code></p>
    <p>oppure sincronizza dall'app Android.</p></div>`;
}

// ---------- home ----------
const PAGE_SIZE = 10;
const store = {
  get: (k, d) => { try { return sessionStorage.getItem(k) ?? d; } catch (_) { return d; } },
  set: (k, v) => { try { sessionStorage.setItem(k, v); } catch (_) {} },
};

async function viewHome() {
  const page = Math.max(0, Number(store.get("runsPage", 0)) || 0);
  const [weekly, monthly, records, list, latest] = await Promise.all([
    api("/api/stats/summary?period=week&count=16"),
    api("/api/stats/summary?period=month&count=24"),
    api("/api/stats/records"),
    api(`/api/runs?limit=${PAGE_SIZE}&offset=${page * PAGE_SIZE}`),
    api("/api/runs?limit=1"),
  ]);
  if (!latest.total) { $view.innerHTML = emptyState(); return; }
  const c = weekly.current, all = weekly.all_time;
  const last = latest.runs[0];

  // togli i mesi vuoti iniziali (tenendone almeno 6)
  const firstFull = monthly.buckets.findIndex((b) => b.runs > 0);
  monthly.buckets = monthly.buckets.slice(Math.max(0, Math.min(firstFull, monthly.buckets.length - 6)));

  $view.innerHTML = `
    <h1>Corse</h1>
    <p class="sub">${all.runs} corse · ${km(all.distance_m)} km in totale · passo medio ${pace(all.pace_s_per_km)} /km</p>
    <div class="grid kpis">
      ${kpi("Questa settimana", km(c.week.distance_m), "km", `${c.week.runs} corse`)}
      ${kpi("Questo mese", km(c.month.distance_m), "km", `${c.month.runs} corse`)}
      ${kpi("Quest'anno", km(c.year.distance_m), "km", `${c.year.runs} corse · ${hours(c.year.duration_s)} h`)}
      ${kpi("Ultima corsa", km(last.distance_m), "km", dateFmt.format(new Date(last.start_time)))}
    </div>
    <div class="card">
      <div class="card-head">
        <h2 id="volume-title"></h2>
        <div class="seg" role="group" aria-label="Periodo">
          <button data-period="week">Settimana</button><button data-period="month">Mese</button>
        </div>
      </div>
      <div class="chart"><canvas id="volume"></canvas></div>
    </div>
    <h2 class="section">Record personali</h2>
    <div class="records">
      ${records.best_efforts.map((e) => `
        <a class="card kpi" href="#/run/${e.run_id}">
          <div class="label">${DIST_LABEL[e.distance_m] || e.distance_m + " m"}</div>
          <div class="value">${dur(e.time_s)}</div>
          <div class="hint">${pace(e.time_s * 1000 / e.distance_m)} /km · ${shortDate.format(new Date(e.date))}${e.estimated ? " · stimato" : ""}</div>
        </a>`).join("")}
      ${records.longest_run ? `<a class="card kpi" href="#/run/${records.longest_run.id}">
          <div class="label">Corsa più lunga</div>
          <div class="value">${km(records.longest_run.distance_m)}<small>km</small></div>
          <div class="hint">${shortDate.format(new Date(records.longest_run.start_time))}</div></a>` : ""}
    </div>
    <div class="card section" id="runs-card">${runsTableHtml(list, page)}</div>`;

  bindRunsTable();
  setupVolumeChart(weekly.buckets, monthly.buckets);
}

function runsTableHtml(list, page) {
  const pages = Math.max(1, Math.ceil(list.total / PAGE_SIZE));
  const from = page * PAGE_SIZE + 1, to = Math.min(list.total, from + list.runs.length - 1);
  return `
    <h2>Ultime corse</h2>
    <div class="table-wrap"><table class="runs">
      <thead><tr><th>Data</th><th class="num">Distanza</th><th class="num">Durata</th>
        <th class="num">Passo</th><th class="num hide-sm">FC media</th><th class="hide-sm"></th></tr></thead>
      <tbody>${list.runs.map((r) => `
        <tr data-id="${r.id}">
          <td>${dateFmt.format(new Date(r.start_time))} <span class="muted">${timeFmt.format(new Date(r.start_time))}</span></td>
          <td class="num">${km(r.distance_m)} km</td>
          <td class="num">${dur(r.duration_s)}</td>
          <td class="num">${pace(r.pace_s_per_km)} /km</td>
          <td class="num hide-sm">${r.avg_hr ? Math.round(r.avg_hr) + " bpm" : "–"}</td>
          <td class="hide-sm">${r.exercise_type === "treadmill" ? '<span class="tag">tapis roulant</span>' : r.has_route ? '<span class="tag">GPS</span>' : ""}</td>
        </tr>`).join("")}</tbody>
    </table></div>
    ${pages > 1 ? `<div class="pager">
      <button class="btn small" data-page="${page - 1}" ${page === 0 ? "disabled" : ""}>‹ Più recenti</button>
      <span class="muted">${from}–${to} di ${list.total} · pagina ${page + 1}/${pages}</span>
      <button class="btn small" data-page="${page + 1}" ${page >= pages - 1 ? "disabled" : ""}>Meno recenti ›</button>
    </div>` : ""}`;
}

function bindRunsTable() {
  const card = document.getElementById("runs-card");
  card.querySelectorAll("tr[data-id]").forEach((tr) =>
    tr.addEventListener("click", () => (location.hash = `#/run/${tr.dataset.id}`)));
  card.querySelectorAll("[data-page]").forEach((b) => b.addEventListener("click", async () => {
    const page = Number(b.dataset.page);
    card.querySelectorAll("[data-page]").forEach((x) => (x.disabled = true));
    try {
      const list = await api(`/api/runs?limit=${PAGE_SIZE}&offset=${page * PAGE_SIZE}`);
      store.set("runsPage", page);
      card.innerHTML = runsTableHtml(list, page);
      bindRunsTable();
      if (card.getBoundingClientRect().top < 0) card.scrollIntoView({ block: "start" });
    } catch (e) {
      if (!(e instanceof StaleRoute)) alertBox("Errore", e.message);
    }
  }));
}

function setupVolumeChart(weeks, months) {
  const views = {
    week: { title: "Km per settimana", buckets: weeks, label: (b) => shortDate.format(new Date(b.period_start)), tip: (l) => `Settimana del ${l}`, bar: 36 },
    month: { title: "Km al mese", buckets: months, label: (b) => monthFmt.format(new Date(b.period_start)), tip: (l) => l, bar: 32 },
  };
  let current = null;
  const draw = (period) => {
    const v = views[period];
    store.set("volumePeriod", period);
    document.getElementById("volume-title").textContent = v.title;
    document.querySelectorAll("[data-period]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.period === period));
    if (current) { current.destroy(); charts = charts.filter((x) => x !== current); }
    current = chart("volume", {
      type: "bar",
      data: {
        labels: v.buckets.map(v.label),
        datasets: [{ data: v.buckets.map((b) => b.distance_m / 1000), backgroundColor: css("--accent"), borderRadius: 6, maxBarThickness: v.bar }],
      },
      options: baseChartOptions({
        plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
          title: (i) => v.tip(i[0].label),
          label: (i) => { const b = v.buckets[i.dataIndex]; return `${km(b.distance_m)} km · ${b.runs} corse`; },
        } } },
      }),
    });
  };
  document.querySelectorAll("[data-period]").forEach((b) => b.addEventListener("click", () => draw(b.dataset.period)));
  draw(store.get("volumePeriod", "week") === "month" ? "month" : "week");
}

// ---------- dettaglio corsa ----------
const ZONES = [
  { name: "Z1", from: 0.5, to: 0.6, color: "--z1" },
  { name: "Z2", from: 0.6, to: 0.7, color: "--z2" },
  { name: "Z3", from: 0.7, to: 0.8, color: "--z3" },
  { name: "Z4", from: 0.8, to: 0.9, color: "--z4" },
  { name: "Z5", from: 0.9, to: 1.01, color: "--z5" },
];

function zoneTimes(hr, hrMax) {
  const t = ZONES.map(() => 0);
  for (let i = 1; i < hr.length; i++) {
    const dt = Math.min(hr[i][0] - hr[i - 1][0], 30);
    const f = hr[i][1] / hrMax;
    let z = ZONES.findIndex((zz) => f >= zz.from && f < zz.to);
    if (z < 0) z = f >= 1 ? 4 : 0;
    t[z] += dt;
  }
  return t;
}

// plugin: bande colorate delle zone FC dietro al grafico
const zoneBands = {
  id: "zoneBands",
  beforeDraw(c, _args, opts) {
    if (!opts.hrMax) return;
    const { ctx, chartArea: a, scales: { y } } = c;
    ctx.save();
    ZONES.forEach((z) => {
      const top = y.getPixelForValue(z.to * opts.hrMax), bot = y.getPixelForValue(z.from * opts.hrMax);
      const t = Math.max(top, a.top), b = Math.min(bot, a.bottom);
      if (b > t) { ctx.fillStyle = css(z.color) + "22"; ctx.fillRect(a.left, t, a.right - a.left, b - t); }
    });
    ctx.restore();
  },
};

async function viewRun(id) {
  const [r, cfg] = await Promise.all([api(`/api/runs/${id}`), api("/api/config")]);
  const hrMax = Number(localStorage.getItem("hrMax")) || cfg.hr_max;
  const start = new Date(r.start_time);
  const zt = r.hr.length ? zoneTimes(r.hr, hrMax) : null;
  const ztTot = zt ? zt.reduce((a, b) => a + b, 0) : 0;

  $view.innerHTML = `
    <a class="back" href="#/">← Tutte le corse</a>
    <h1>${esc(r.title) || (r.exercise_type === "treadmill" ? "Corsa su tapis roulant" : "Corsa")}</h1>
    <p class="sub">${dateFmt.format(start)} alle ${timeFmt.format(start)} · fonte: ${r.sources.join(", ")}</p>
    <div class="grid kpis">
      ${kpi("Distanza", km(r.distance_m), "km")}
      ${kpi("Durata", dur(r.duration_s))}
      ${kpi("Passo medio", pace(r.pace_s_per_km), "/km")}
      ${kpi("FC media", r.avg_hr ? Math.round(r.avg_hr) : "–", "bpm", r.max_hr ? `max ${Math.round(r.max_hr)}` : "")}
      ${r.avg_cadence ? kpi("Cadenza", Math.round(r.avg_cadence), "spm") : ""}
      ${r.elevation_gain_m ? kpi("Dislivello", Math.round(r.elevation_gain_m), "m") : ""}
      ${r.calories ? kpi("Calorie", Math.round(r.calories), "kcal") : ""}
    </div>
    ${r.route.length ? `<div class="card"><div id="map"></div></div>` : ""}
    <div class="grid two section">
      ${r.hr.length ? `<div class="card"><h2>Frequenza cardiaca</h2><div class="chart"><canvas id="hr"></canvas></div></div>` : ""}
      ${r.speed.length ? `<div class="card"><h2>Passo</h2><div class="chart"><canvas id="pace"></canvas></div></div>` : ""}
      ${zt ? `<div class="card"><h2>Tempo nelle zone <span class="muted" style="font-weight:400">(FC max
          <input id="hrmax" type="number" value="${hrMax}" min="120" max="230" style="width:4.2em">)</span></h2>
        <div class="zones">${ZONES.map((z, i) => `
          <div class="zone"><b>${z.name}</b>
            <div class="bar"><span style="width:${ztTot ? (zt[i] / ztTot) * 100 : 0}%;background:var(${z.color})"></span></div>
            <div class="t">${dur(zt[i])}</div></div>`).join("")}</div></div>` : ""}
      ${r.splits.length ? `<div class="card"><h2>Splits</h2><div class="chart"><canvas id="splits"></canvas></div></div>` : ""}
      ${r.elevation.length > 1 ? `<div class="card"><h2>Altitudine</h2><div class="chart"><canvas id="elev"></canvas></div></div>` : ""}
      ${r.best_efforts.length ? `<div class="card"><h2>Migliori tempi in questa corsa</h2>
        <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(110px,1fr))">${r.best_efforts.map((e) =>
          kpi(DIST_LABEL[e.distance_m] || `${e.distance_m} m`, dur(e.time_s), "", e.estimated ? "stimato" : `${pace(e.time_s * 1000 / e.distance_m)} /km`)).join("")}</div></div>` : ""}
    </div>`;

  const hrInput = document.getElementById("hrmax");
  if (hrInput) hrInput.addEventListener("change", () => {
    try { localStorage.setItem("hrMax", hrInput.value); } catch (_) {}
    route();
  });

  const accent = css("--accent");
  const xTime = { type: "linear", grid: { display: false }, ticks: { color: css("--muted"), callback: (v) => dur(v), maxTicksLimit: 7 } };
  const tooltipTime = { title: (i) => dur(i[0].parsed.x) };

  if (r.route.length) {
    map = L.map("map", { scrollWheelZoom: false });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, attribution: "© OpenStreetMap",
    }).addTo(map);
    const line = L.polyline(r.route, { color: accent, weight: 4 }).addTo(map);
    L.circleMarker(r.route[0], { radius: 6, color: "#2f9e44", fillOpacity: 1 }).addTo(map);
    L.circleMarker(r.route[r.route.length - 1], { radius: 6, color: "#c92a2a", fillOpacity: 1 }).addTo(map);
    map.fitBounds(line.getBounds(), { padding: [20, 20] });
  }

  if (r.hr.length) {
    chart("hr", {
      type: "line",
      data: { datasets: [{ data: r.hr.map(([x, y]) => ({ x, y })), borderColor: css("--z5"), borderWidth: 1.5, pointRadius: 0, tension: 0.2 }] },
      options: baseChartOptions({
        scales: { x: xTime, y: { grid: { color: css("--grid") }, ticks: { color: css("--muted") }, suggestedMin: hrMax * 0.5, suggestedMax: hrMax } },
        plugins: { legend: { display: false }, zoneBands: { hrMax }, tooltip: { displayColors: false, callbacks: { ...tooltipTime, label: (i) => `${i.parsed.y} bpm` } } },
      }),
      plugins: [zoneBands],
    });
  }

  if (r.speed.length) {
    // passo in s/km, asse invertito (più in alto = più veloce); scarta le soste
    const pts = r.speed.filter(([, v]) => v > 1.2).map(([x, v]) => ({ x, y: 1000 / v }));
    chart("pace", {
      type: "line",
      data: { datasets: [{ data: pts, borderColor: accent, borderWidth: 1.5, pointRadius: 0, tension: 0.3 }] },
      options: baseChartOptions({
        scales: { x: xTime, y: { reverse: true, grid: { color: css("--grid") }, ticks: { color: css("--muted"), callback: (v) => pace(v) } } },
        plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: { ...tooltipTime, label: (i) => `${pace(i.parsed.y)} /km` } } },
      }),
    });
  }

  if (r.splits.length) {
    const full = r.splits.filter((s) => s.distance_m >= 999);
    const best = Math.min(...(full.length ? full : r.splits).map((s) => s.pace_s_per_km));
    chart("splits", {
      type: "bar",
      data: {
        labels: r.splits.map((s) => (s.distance_m < 1000 ? `${(s.distance_m / 1000).toFixed(2)}` : s.km)),
        datasets: [{ data: r.splits.map((s) => s.pace_s_per_km), borderRadius: 4,
          backgroundColor: r.splits.map((s) => (s.pace_s_per_km === best ? accent : accent + "88")) }],
      },
      options: baseChartOptions({
        indexAxis: "y",
        scales: {
          x: { beginAtZero: false, min: Math.floor((best * 0.92) / 15) * 15,
               grid: { color: css("--grid") }, ticks: { color: css("--muted"), callback: (v) => pace(v) } },
          y: { grid: { display: false }, ticks: { color: css("--muted") }, title: { display: true, text: "km", color: css("--muted") } },
        },
        plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
          title: (i) => `Km ${i[0].label}`, label: (i) => `${pace(i.parsed.x)} /km`,
        } } },
      }),
    });
    document.getElementById("splits").parentElement.style.height = `${Math.max(200, r.splits.length * 24 + 40)}px`;
  }

  if (r.elevation.length > 1) {
    chart("elev", {
      type: "line",
      data: { datasets: [{ data: r.elevation.map(([x, y]) => ({ x, y })), borderColor: css("--muted"), backgroundColor: css("--grid"), fill: true, borderWidth: 1.5, pointRadius: 0 }] },
      options: baseChartOptions({
        scales: { x: xTime, y: { grid: { color: css("--grid") }, ticks: { color: css("--muted"), callback: (v) => `${v} m` } } },
        plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: { ...tooltipTime, label: (i) => `${Math.round(i.parsed.y)} m` } } },
      }),
    });
  }
}

// ---------- pasti ----------
// le scritture (analisi AI, salvataggi) richiedono INGEST_TOKEN: lo chiediamo una volta e lo ricordiamo
const TOKEN_KEY = "ingestToken";
function getToken() { try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (_) { return ""; } }
function setToken(t) { try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); } catch (_) {} }

// riquadri nella pagina invece di prompt/confirm/alert, che alcuni browser integrati (es. VS Code) non supportano.
// Risolve con il testo inserito (se input), true per OK, false/"" per Annulla.
function modal({ title, html, input = false, cancel = true, ok = "OK" }) {
  return new Promise((resolve) => {
    const box = document.createElement("div");
    box.className = "modal-bg";
    box.innerHTML = `
      <form class="card modal">
        <b>${esc(title)}</b>
        ${html ? `<p class="muted">${html}</p>` : ""}
        ${input ? `<input class="field" type="password" autocomplete="off" required>` : ""}
        <div class="actions">${cancel ? `<button type="button" class="btn">Annulla</button>` : ""}<button class="btn primary">${esc(ok)}</button></div>
      </form>`;
    const field = box.querySelector("input");
    const done = (v) => { box.remove(); resolve(v); };
    box.querySelector("form").onsubmit = (e) => { e.preventDefault(); done(field ? field.value.trim() : true); };
    const no = box.querySelector("button[type=button]");
    if (no) no.onclick = () => done(field ? "" : false);
    document.body.appendChild(box);
    (field || box.querySelector(".primary")).focus();
  });
}
const confirmBox = (title) => modal({ title, ok: "Elimina" });
const alertBox = (title, text) => modal({ title, html: esc(text), cancel: false });

let tokenAsk = null;
function askToken(wrong) {
  return tokenAsk ||= modal({
    title: "Token del server",
    html: `${wrong ? "Token non valido, riprova. " : ""}È il valore di <code>INGEST_TOKEN</code> nel file <code>.env</code>. Viene ricordato in questo browser.`,
    input: true,
  }).finally(() => { tokenAsk = null; });
}

async function authFetch(path, opts = {}, retry = true) {
  let token = getToken();
  if (!token) {
    token = await askToken(!retry);
    if (!token) throw new Error("Token mancante");
    setToken(token);
  }
  const r = await fetch(path, { ...opts, headers: { ...(opts.headers || {}), Authorization: `Bearer ${token}` } });
  if (r.status === 401) {
    setToken("");
    if (retry) return authFetch(path, opts, false);
  }
  if (!r.ok) {
    let detail = `${r.status}`;
    try { detail = (await r.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return r;
}
const postJson = (path, body) => authFetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

const MACROS = ["calories", "protein", "carbs", "fat", "fiber"];
const MEAL_TYPES = ["colazione", "pranzo", "spuntino", "cena"];
const n0 = (v) => (v == null ? "–" : Math.round(v).toLocaleString("it-IT"));
const n1 = (v) => (v == null ? "–" : (Math.round(v * 10) / 10).toLocaleString("it-IT"));
const qty = (amount, unit) => `${n1(amount)} ${unit}`;
const dayFmt = new Intl.DateTimeFormat("it-IT", { weekday: "long", day: "numeric", month: "long" });

function guessMealType(d = new Date()) {
  const h = d.getHours() + d.getMinutes() / 60;
  return h < 10.5 ? "colazione" : h < 15 ? "pranzo" : h < 18.5 ? "spuntino" : "cena";
}
function localInputValue(d = new Date()) {
  const p = (x) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

// anteprima del pasto analizzato, conservata se la vista viene ridisegnata
let foodDraft = null;

function draftItem(f) {
  const amount = Number(f.amount) || 0, amountG = Number(f.amount_g) || 0;
  return {
    kind: f.kind === "supplement" ? "supplement" : "food", source: f.source || "db", ref_id: f.ref_id ?? null,
    name: f.name || "?", brand: f.brand || null, amount, unit: f.unit || "g", amount_g: amountG,
    estimated_amount: !!f.estimated_amount,
    g_per_unit: amount ? amountG / amount : 0,
    ...Object.fromEntries(MACROS.map((m) => [`base_${m}_100g`, Number(f[`base_${m}_100g`]) || 0])),
  };
}
const itemValue = (it, m) => (it[`base_${m}_100g`] * it.amount_g) / 100;

function renderPreview() {
  const $p = document.getElementById("preview");
  if (!$p) return;
  if (!foodDraft) { $p.innerHTML = ""; return; }
  const items = foodDraft.items;
  if (!items.length) {
    $p.innerHTML = `<p class="muted">Nessun alimento riconosciuto.</p>
      <div class="actions"><button class="btn" id="cancel-meal">Chiudi</button></div>`;
    document.getElementById("cancel-meal").onclick = () => { foodDraft = null; renderPreview(); };
    return;
  }
  const tot = Object.fromEntries(MACROS.map((m) => [m, items.reduce((a, it) => a + itemValue(it, m), 0)]));
  $p.innerHTML = `
    <div class="table-wrap" style="margin:0"><table class="items">
      <thead><tr><th>Alimento</th><th>Quantità</th><th>kcal</th><th>P</th><th>C</th><th>G</th><th class="hide-sm">Fibre</th><th></th></tr></thead>
      <tbody>${items.map((it, i) => `
        <tr>
          <td>${esc(it.name)}${it.brand ? ` <span class="muted">· ${esc(it.brand)}</span>` : ""}
            ${it.kind === "supplement" ? '<span class="tag">integratore</span>' : ""}
            ${it.source === "catalog" ? '<span class="tag">catalogo</span>' : ""}
            ${it.estimated_amount ? `<span class="tag" title="${n0(it.amount_g)} g stimati">stimato</span>` : ""}</td>
          <td><input class="field" type="number" min="0" step="any" value="${it.amount}" data-i="${i}"> ${esc(it.unit)}</td>
          <td>${n0(itemValue(it, "calories"))}</td><td>${n1(itemValue(it, "protein"))}</td>
          <td>${n1(itemValue(it, "carbs"))}</td><td>${n1(itemValue(it, "fat"))}</td>
          <td class="hide-sm">${n1(itemValue(it, "fiber"))}</td>
          <td><button class="btn ghost small" data-del="${i}" title="Togli">✕</button></td>
        </tr>`).join("")}</tbody>
      <tfoot><tr><td>Totale</td><td></td><td>${n0(tot.calories)}</td><td>${n1(tot.protein)}</td>
        <td>${n1(tot.carbs)}</td><td>${n1(tot.fat)}</td><td class="hide-sm">${n1(tot.fiber)}</td><td></td></tr></tfoot>
    </table></div>
    <div class="actions">
      <button class="btn" id="cancel-meal">Annulla</button>
      <button class="btn primary" id="save-meal">Salva pasto</button>
    </div>`;

  $p.querySelectorAll("input[data-i]").forEach((inp) => inp.addEventListener("change", () => {
    const it = items[inp.dataset.i];
    it.amount = Math.max(0, Number(inp.value) || 0);
    it.amount_g = it.unit === "g" ? it.amount : it.unit === "mg" ? it.amount / 1000 : it.amount * it.g_per_unit;
    if (it.unit === "g") it.estimated_amount = false;
    renderPreview();
  }));
  $p.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => {
    items.splice(Number(b.dataset.del), 1);
    renderPreview();
  }));
  document.getElementById("cancel-meal").onclick = () => { foodDraft = null; renderPreview(); };
  document.getElementById("save-meal").onclick = saveMeal;
}

async function saveMeal() {
  const btn = document.getElementById("save-meal");
  btn.disabled = true;
  try {
    await postJson("/api/meals", {
      eaten_at: document.getElementById("meal-time").value || null,
      meal_type: document.getElementById("meal-type").value || null,
      raw_text: foodDraft.text,
      items: foodDraft.items.map(({ g_per_unit, ...it }) => it),
    });
    foodDraft = null;
    document.getElementById("meal-text").value = "";
    await route();
  } catch (e) {
    btn.disabled = false;
    alertBox("Salvataggio non riuscito", e.message);
  }
}

function addStep($steps, ev) {
  const div = document.createElement("div");
  div.className = `step ${ev.level || ""}`;
  div.innerHTML = `<span class="t">${ev.t != null ? `+${Number(ev.t).toFixed(1)}s` : ""}</span>${esc(ev.icon || "")} ${esc(ev.text)}`;
  $steps.appendChild(div);
  $steps.scrollTop = $steps.scrollHeight;
}

async function analyzeMeal() {
  const $text = document.getElementById("meal-text"), $btn = document.getElementById("analyze");
  const $steps = document.getElementById("steps");
  const text = $text.value.trim();
  if (text.length < 3) { $text.focus(); return; }
  foodDraft = null;
  renderPreview();
  $btn.disabled = true;
  $steps.hidden = false;
  $steps.innerHTML = "";
  $steps.classList.add("running");
  addStep($steps, { icon: "⏳", text: "Invio al server…" });
  try {
    const r = await postJson("/api/food/analyze", { query: text });
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = "";
    const handle = (ev) => {
      if (ev.type === "step") addStep($steps, ev);
      else if (ev.type === "error") addStep($steps, { icon: "❌", text: ev.detail, level: "error", t: ev.t });
      else if (ev.type === "result") {
        addStep($steps, { icon: "✅", text: `Fatto: ${ev.foods.length} voci da controllare qui sotto`, level: "ok", t: ev.t });
        foodDraft = { text, items: ev.foods.map(draftItem) };
        renderPreview();
      }
    };
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i).trim();
        buf = buf.slice(i + 1);
        if (line) handle(JSON.parse(line));
      }
    }
  } catch (e) {
    addStep($steps, { icon: "❌", text: e.message, level: "error" });
  } finally {
    $steps.classList.remove("running");
    $btn.disabled = false;
  }
}

// voce: dettatura del browser dove è permessa (HTTPS/localhost), altrimenti registratore del telefono + Gemini
let recognition = null;
function setupVoice() {
  const $mic = document.getElementById("mic"), $file = document.getElementById("audio-file");
  const $text = document.getElementById("meal-text");
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const append = (t) => { $text.value = [$text.value.trim(), t.trim()].filter(Boolean).join(" "); };

  $mic.onclick = () => {
    if (!(SR && window.isSecureContext)) { $file.click(); return; }
    if (recognition) { recognition.stop(); return; }
    const base = $text.value.trim();
    recognition = new SR();
    recognition.lang = "it-IT";
    recognition.interimResults = true;
    recognition.onresult = (e) => {
      const t = Array.from(e.results).map((r) => r[0].transcript).join(" ");
      $text.value = [base, t.trim()].filter(Boolean).join(" ");
    };
    recognition.onerror = (e) => { if (e.error === "not-allowed") $file.click(); };
    recognition.onend = () => { recognition = null; $mic.classList.remove("rec"); };
    $mic.classList.add("rec");
    recognition.start();
  };

  $file.onchange = async () => {
    const f = $file.files[0];
    $file.value = "";
    if (!f) return;
    const $steps = document.getElementById("steps");
    $steps.hidden = false;
    addStep($steps, { icon: "🎙️", text: `Trascrivo l'audio (${Math.round(f.size / 1024)} KB)…` });
    $mic.disabled = true;
    try {
      const fd = new FormData();
      fd.append("file", f);
      const { text } = await (await authFetch("/api/food/transcribe", { method: "POST", body: fd })).json();
      append(text);
      addStep($steps, { icon: "📝", text: text ? "Trascritto: controlla il testo e premi Analizza" : "Nessun testo riconosciuto", level: text ? "ok" : "warn" });
    } catch (e) {
      addStep($steps, { icon: "❌", text: `Trascrizione: ${e.message}`, level: "error" });
    } finally {
      $mic.disabled = false;
    }
  };
}

function mealHtml(m) {
  const t = new Date(m.eaten_at);
  return `<div class="meal">
    <div class="meal-head">
      <b>${timeFmt.format(t)}</b>${m.meal_type ? ` <span class="tag">${esc(m.meal_type)}</span>` : ""}
      <span class="kcal">${n0(m.totals.calories)} kcal</span>
      <button class="btn ghost small" data-del-meal="${m.id}" title="Elimina pasto">🗑</button>
    </div>
    ${m.raw_text ? `<div class="meal-text">“${esc(m.raw_text)}”</div>` : ""}
    <ul>${m.items.map((i) => `<li>${esc(i.name)}${i.brand ? ` <span class="muted">· ${esc(i.brand)}</span>` : ""}
      — ${qty(i.amount, i.unit)}${i.estimated_amount ? ` <span class="muted">(≈${n0(i.amount_g)} g)</span>` : ""}
      ${i.kind === "supplement" ? '<span class="chip">integratore</span>' : ""}
      <span class="muted">· ${n0(i.calories)} kcal · P ${n1(i.protein)} · C ${n1(i.carbs)} · G ${n1(i.fat)}</span></li>`).join("")}</ul>
  </div>`;
}

function historyHtml(meals) {
  if (!meals.length) return `<div class="card empty">Nessun pasto registrato. Scrivi o detta cosa hai mangiato qui sopra.</div>`;
  const days = new Map();
  for (const m of meals) {
    const key = m.local_time.slice(0, 10);
    if (!days.has(key)) days.set(key, []);
    days.get(key).push(m);
  }
  return [...days].map(([day, ms]) => {
    const tot = Object.fromEntries(MACROS.map((k) => [k, ms.reduce((a, m) => a + m.totals[k], 0)]));
    return `<div class="card day">
      <div class="day-head"><b>${dayFmt.format(new Date(`${day}T12:00`))}</b>
        <span class="muted">${n0(tot.calories)} kcal · P ${n0(tot.protein)} g · C ${n0(tot.carbs)} g · G ${n0(tot.fat)} g · fibre ${n0(tot.fiber)} g</span></div>
      ${ms.map(mealHtml).join("")}
    </div>`;
  }).join("");
}

function catalogHtml(items) {
  return `<details class="card section" id="catalog">
    <summary>Catalogo personale (${items.length})</summary>
    <p class="muted" style="margin-top:0">Integratori e alimenti abituali: l'AI li cerca prima del database. Valori per 100 g;
      nelle note puoi scrivere conversioni come “1 capsula ≈ 1 g”.</p>
    <div class="table-wrap" style="margin:0"><table class="items">
      <thead><tr><th>Nome</th><th>Tipo</th><th>Unità</th><th>kcal</th><th>P</th><th>C</th><th>G</th><th class="hide-sm">Note</th><th></th></tr></thead>
      <tbody>${items.map((c) => `<tr>
        <td>${esc(c.name)}${c.aliases ? `<br><span class="muted" style="font-size:.8rem">${esc(c.aliases)}</span>` : ""}</td>
        <td>${c.kind === "supplement" ? "integratore" : "alimento"}</td><td>${esc(c.default_unit)}</td>
        <td>${n0(c.calories_100g)}</td><td>${n1(c.protein_100g)}</td><td>${n1(c.carbs_100g)}</td><td>${n1(c.fat_100g)}</td>
        <td class="hide-sm" style="white-space:normal">${esc(c.notes)}</td>
        <td><button class="btn ghost small" data-del-cat="${c.id}" title="Elimina">✕</button></td></tr>`).join("")}</tbody>
    </table></div>
    <form class="catalog-form" id="catalog-form">
      <input class="field wide" name="name" placeholder="Nome (es. Whey Isolate)" required>
      <input class="field wide" name="aliases" placeholder="Alias, separati da virgola">
      <select class="field" name="kind"><option value="supplement">integratore</option><option value="food">alimento</option></select>
      <input class="field" name="default_unit" placeholder="Unità (g, mg, capsule…)" value="g">
      <input class="field" name="calories_100g" type="number" step="any" min="0" placeholder="kcal/100g">
      <input class="field" name="protein_100g" type="number" step="any" min="0" placeholder="Proteine">
      <input class="field" name="carbs_100g" type="number" step="any" min="0" placeholder="Carboidrati">
      <input class="field" name="fat_100g" type="number" step="any" min="0" placeholder="Grassi">
      <input class="field" name="fiber_100g" type="number" step="any" min="0" placeholder="Fibre">
      <input class="field wide" name="notes" placeholder="Note (es. 1 capsula ≈ 1 g)">
      <button class="btn primary" type="submit">Aggiungi</button>
    </form>
  </details>`;
}

async function viewFood() {
  const [cfg, daily, list, catalog] = await Promise.all([
    api("/api/config"), api("/api/meals/daily?days=30"), api("/api/meals?limit=300"), api("/api/food/catalog"),
  ]);
  const days = daily.days, today = days[days.length - 1];
  const last7 = days.slice(-7).filter((d) => d.meals);
  const avg7 = last7.length ? last7.reduce((a, d) => a + d.calories, 0) / last7.length : null;
  let catalogOpen = false;
  try { catalogOpen = sessionStorage.getItem("catalogOpen") === "1"; } catch (_) {}

  $view.innerHTML = `
    <h1>Pasti</h1>
    <p class="sub">Scrivi o detta cosa hai mangiato: l'AI cerca gli alimenti e calcola i valori, tu controlli e salvi.</p>
    ${cfg.food_enabled ? "" : `<div class="card notice">Analisi AI non configurata: imposta <code>GEMINI_API_KEY</code> e
      <code>TIDB_HOST</code>/<code>TIDB_USER</code>/<code>TIDB_PASSWORD</code> nel file <code>.env</code> e riavvia il container.</div>`}
    <div class="card">
      <textarea id="meal-text" class="field" rows="3" placeholder="Es. 80 g di pasta al pomodoro, una mela e 6 g di creatina"></textarea>
      <div class="food-controls">
        <button class="btn" id="mic" title="Detta il pasto">🎤</button>
        <input type="file" id="audio-file" accept="audio/*" capture hidden>
        <input class="field" type="datetime-local" id="meal-time" value="${localInputValue()}">
        <select class="field" id="meal-type">${MEAL_TYPES.map((t) => `<option value="${t}"${t === guessMealType() ? " selected" : ""}>${t}</option>`).join("")}</select>
        <span class="spacer"></span>
        <button class="btn primary" id="analyze"${cfg.food_enabled ? "" : " disabled"}>Analizza</button>
      </div>
      <div id="steps" class="steps" hidden></div>
      <div id="preview" class="preview"></div>
    </div>
    <div class="grid kpis section">
      ${kpi("Calorie oggi", n0(today.calories), "kcal", `${today.meals} ${today.meals === 1 ? "pasto" : "pasti"}${avg7 != null ? ` · media 7 gg ${n0(avg7)}` : ""}`)}
      ${kpi("Proteine", n0(today.protein), "g")}
      ${kpi("Carboidrati", n0(today.carbs), "g")}
      ${kpi("Grassi", n0(today.fat), "g")}
      ${kpi("Fibre", n0(today.fiber), "g")}
    </div>
    ${today.supplements.length ? `<div class="card"><h2>Integratori di oggi</h2><div class="chips">
      ${today.supplements.map((s) => `<span class="chip">${esc(s.name)} ${qty(s.amount, s.unit)}</span>`).join("")}</div></div>` : ""}
    <div class="card section">
      <h2>Calorie al giorno <span class="muted" style="font-weight:400">(ultimi 30 giorni)</span></h2>
      <div class="chart"><canvas id="kcal"></canvas></div>
    </div>
    <h2 class="section" style="margin-top:22px">Storico</h2>
    ${historyHtml(list.meals)}
    ${catalogHtml(catalog.items)}`;

  if (foodDraft) document.getElementById("meal-text").value = foodDraft.text;
  renderPreview();
  setupVoice();
  document.getElementById("analyze").onclick = analyzeMeal;
  document.getElementById("meal-text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) analyzeMeal();
  });

  $view.querySelectorAll("[data-del-meal]").forEach((b) => b.addEventListener("click", async () => {
    if (!(await confirmBox("Eliminare questo pasto?"))) return;
    try { await authFetch(`/api/meals/${b.dataset.delMeal}`, { method: "DELETE" }); await route(); }
    catch (e) { alertBox("Errore", e.message); }
  }));

  const $cat = document.getElementById("catalog");
  $cat.open = catalogOpen;
  $cat.addEventListener("toggle", () => { try { sessionStorage.setItem("catalogOpen", $cat.open ? "1" : "0"); } catch (_) {} });
  $cat.querySelectorAll("[data-del-cat]").forEach((b) => b.addEventListener("click", async () => {
    if (!(await confirmBox("Eliminare questa voce dal catalogo?"))) return;
    try { await authFetch(`/api/food/catalog/${b.dataset.delCat}`, { method: "DELETE" }); await route(); }
    catch (e) { alertBox("Errore", e.message); }
  }));
  document.getElementById("catalog-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.target));
    for (const k of ["calories_100g", "protein_100g", "carbs_100g", "fat_100g", "fiber_100g"]) data[k] = Number(data[k]) || 0;
    try { await postJson("/api/food/catalog", data); await route(); }
    catch (err) { alertBox("Errore", err.message); }
  });

  chart("kcal", {
    type: "bar",
    data: {
      labels: days.map((d) => shortDate.format(new Date(`${d.date}T12:00`))),
      datasets: [{ data: days.map((d) => d.calories), backgroundColor: css("--accent"), borderRadius: 6, maxBarThickness: 28 }],
    },
    options: baseChartOptions({
      plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
        label: (i) => { const d = days[i.dataIndex]; return [`${n0(d.calories)} kcal · ${d.meals} ${d.meals === 1 ? "pasto" : "pasti"}`, `P ${n0(d.protein)} g · C ${n0(d.carbs)} g · G ${n0(d.fat)} g`]; },
      } } },
    }),
  });
}

// ---------- router ----------
async function route() {
  routeSeq++;
  cleanup();
  const h = location.hash || "#/";
  const m = h.match(/^#\/run\/(\d+)/);
  const section = h.startsWith("#/food") ? "food" : "home";   // #/trend (vecchia pagina Andamento) ora è nella home
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === section));
  $view.innerHTML = `<p class="muted">Caricamento…</p>`;
  try {
    if (m) await viewRun(m[1]);
    else if (section === "food") await viewFood();
    else await viewHome();
    window.scrollTo(0, 0);
  } catch (err) {
    if (err instanceof StaleRoute) return;
    $view.innerHTML = `<div class="card empty">Errore nel caricamento: ${esc(err.message)}</div>`;
  }
}
window.addEventListener("hashchange", route);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", route);
route();
