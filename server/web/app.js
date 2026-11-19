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
    <div class="card section">
      <div class="card-head">
        <h2 id="volume-title"></h2>
        <div class="seg" role="group" aria-label="Periodo">
          <button data-period="week">Settimana</button><button data-period="month">Mese</button>
        </div>
      </div>
      <div class="chart"><canvas id="volume"></canvas></div>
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
  if (r.gym_session) setTimeout(() => {
    const $s = document.createElement("div");
    $s.className = "card section";
    $s.innerHTML = `<div class="card-head"><h2>Allenamento in palestra: ${esc(r.gym_session.name)}</h2><a class="btn small" href="#/gym/history/${r.gym_session.id}">Apri</a></div>
      <div class="grid kpis">${kpi("Serie", r.gym_session.sets_done)}${kpi("Volume", n0(r.gym_session.volume_kg), "kg")}</div>${sessionDetailHtml(r.gym_session)}`;
    $view.querySelector("h1")?.parentElement && $view.querySelector(".grid.kpis")?.after($s);
  });
  const hrMax = Number(localStorage.getItem("hrMax")) || cfg.hr_max;
  const start = new Date(r.start_time);
  const zt = r.hr.length ? zoneTimes(r.hr, hrMax) : null;
  const ztTot = zt ? zt.reduce((a, b) => a + b, 0) : 0;

  $view.innerHTML = `
    ${store.get("lastList", "") === "#/runs"
      ? `<a class="back" href="#/runs">← Tutte le corse</a>` : `<a class="back" href="#/activities">← Tutte le attività</a>`}
    <h1>${esc(r.title) || (r.exercise_type === "treadmill" ? "Corsa su tapis roulant" : actType(r.exercise_type).label)}${r.auto_detected ? ' <span class="tag">automatica</span>' : ""}</h1>
    <p class="sub">${dateFmt.format(start)} alle ${timeFmt.format(start)} · fonte: ${r.sources.join(", ")}</p>
    <div class="grid kpis">
      ${r.distance_m ? kpi("Distanza", km(r.distance_m), "km") : ""}
      ${kpi("Durata", dur(r.duration_s))}
      ${r.distance_m ? kpi("Passo medio", pace(r.pace_s_per_km), "/km") : ""}
      ${kpi("FC media", r.avg_hr ? Math.round(r.avg_hr) : "–", "bpm", r.max_hr ? `max ${Math.round(r.max_hr)}` : "")}
      ${r.avg_cadence ? kpi("Cadenza", Math.round(r.avg_cadence), "spm") : ""}
      ${r.elevation_gain_m ? kpi("Dislivello", Math.round(r.elevation_gain_m), "m") : ""}
      ${r.calories ? kpi("Calorie", Math.round(r.calories), "kcal") : ""}
    </div>
    ${r.route.length ? `<div class="card"><div id="map"></div></div>` : ""}
    <div class="grid two section">
      ${r.hr.length ? `<div class="card"><h2>Frequenza cardiaca</h2><div class="chart"><canvas id="hr"></canvas></div></div>` : ""}
      ${r.speed.length ? `<div class="card"><h2>Passo</h2><div class="chart"><canvas id="pace"></canvas></div></div>` : ""}
      ${r.cadence?.length ? `<div class="card"><h2>Cadenza</h2><div class="chart"><canvas id="cadence"></canvas></div></div>` : ""}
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
          kpi(DIST_LABEL[e.distance_m] || `${e.distance_m} m`, dur(e.time_s), "",
            (RANK_BADGE[e.rank] ? `<span class="tag rank r${e.rank}">${RANK_BADGE[e.rank]}</span> ` : "") +
            (e.estimated ? "stimato" : `${pace(e.time_s * 1000 / e.distance_m)} /km`))).join("")}</div></div>` : ""}
    </div>
    ${dynamicsCard(r.dynamics)}
    ${extraMetricsCard({ steps: r.steps, ...r.extra_metrics })}`;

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
    const minSpeed = isRunType(r.exercise_type) ? 1.2 : 0.4;   // m/s: sotto è una sosta
    const pts = r.speed.filter(([, v]) => v > minSpeed).map(([x, v]) => ({ x, y: 1000 / v }));
    chart("pace", {
      type: "line",
      data: { datasets: [{ data: pts, borderColor: accent, borderWidth: 1.5, pointRadius: 0, tension: 0.3 }] },
      options: baseChartOptions({
        scales: { x: xTime, y: { reverse: true, grid: { color: css("--grid") }, ticks: { color: css("--muted"), callback: (v) => pace(v) } } },
        plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: { ...tooltipTime, label: (i) => `${pace(i.parsed.y)} /km` } } },
      }),
    });
  }

  if (r.cadence?.length) {
    chart("cadence", {
      type: "line",
      data: { datasets: [{ data: r.cadence.map(([x, y]) => ({ x, y })), borderColor: css("--z2"), borderWidth: 1.5, pointRadius: 0, tension: 0.3 }] },
      options: baseChartOptions({
        scales: { x: xTime, y: { grid: { color: css("--grid") }, ticks: { color: css("--muted") } } },
        plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: { ...tooltipTime, label: (i) => `${Math.round(i.parsed.y)} spm` } } },
      }),
    });
  }

  for (const [k, d] of Object.entries(r.dynamics || {})) {
    const def = DYNAMICS[k];
    if (!def || !d.samples?.length || !document.getElementById(`dyn-${k}`)) continue;
    chart(`dyn-${k}`, {
      type: "line",
      data: { datasets: [{ data: d.samples.map(([x, y]) => ({ x, y: def.value(y) })), borderColor: css(SCORE[d.overall_score]?.color || "--muted"), borderWidth: 1.2, pointRadius: 0, tension: 0.3 }] },
      options: baseChartOptions({
        scales: { x: { ...xTime, min: 0, max: d.samples[d.samples.length - 1][0], ticks: { ...xTime.ticks, maxTicksLimit: 4 } }, y: { grid: { color: css("--grid") }, ticks: { color: css("--muted"), maxTicksLimit: 4 } } },
        plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: { ...tooltipTime, label: (i) => `${def.fmt(i.parsed.y)} ${def.unit}` } } },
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

// ---------- tecnica di corsa e altre metriche ----------
const RANK_BADGE = { 1: "🏆 Record", 2: "🥈 2° tempo", 3: "🥉 3° tempo" };

// punteggio dell'orologio per la tecnica di corsa (0-2); score_ratio = % del tempo in ciascun punteggio
const SCORE = [
  { label: "da migliorare", color: "--z5" },
  { label: "nella media", color: "--z3" },
  { label: "ottimo", color: "--z2" },
];
// value: dal dato grezzo all'unità mostrata
const DYNAMICS = {
  stiffness: { label: "Rigidità", unit: "kN/m", value: (v) => v / 1000, fmt: (v) => v.toFixed(1),
    hint: "Quanto la gamba lavora da molla: più alta, più energia restituita a ogni passo." },
  effective_contact_time: { label: "Tempo di contatto", unit: "ms", value: (v) => v, fmt: (v) => Math.round(v),
    hint: "Quanto resta il piede a terra a ogni passo." },
  effective_flight_time: { label: "Tempo di volo", unit: "ms", value: (v) => v, fmt: (v) => Math.round(v),
    hint: "Quanto si resta in aria tra un appoggio e l'altro." },
  undulation: { label: "Oscillazione verticale", unit: "cm", value: (v) => v * 100, fmt: (v) => v.toFixed(1),
    hint: "Quanto sale e scende il corpo a ogni passo." },
  regularity: { label: "Regolarità", unit: "%", value: (v) => v * 100, fmt: (v) => v.toFixed(1),
    hint: "Quanto sono uguali tra loro i passi." },
  asymmetry: { label: "Asimmetria", unit: "%", value: (v) => Math.abs(v) * 100, fmt: (v) => v.toFixed(1),
    hint: "Differenza tra gamba sinistra e destra." },
};

function dynamicsCard(dyn) {
  const keys = Object.keys(DYNAMICS).filter((k) => dyn?.[k]);
  if (!keys.length) return "";
  return `<div class="card section"><h2>Tecnica di corsa</h2><div class="dyn-grid">${keys.map((k) => {
    const def = DYNAMICS[k], d = dyn[k], sc = SCORE[d.overall_score];
    const ratio = (d.score_ratio || []).slice(0, 3);
    return `<div class="dyn">
      <div class="dyn-head"><b>${def.label}</b>${sc ? `<span class="tag" style="background:color-mix(in srgb, var(${sc.color}) 16%, transparent);color:var(${sc.color})">${sc.label}</span>` : ""}</div>
      <div class="dyn-val">${d.mean != null ? def.fmt(def.value(d.mean)) : "–"}<small>${def.unit}</small></div>
      ${ratio.length === 3 ? `<div class="ratio" title="${ratio.map((x, i) => `${SCORE[i].label}: ${Math.round(x)}%`).join(" · ")}">${ratio.map((x, i) =>
        `<span style="width:${x}%;background:var(${SCORE[i].color})"></span>`).join("")}</div>` : ""}
      <div class="hint">${def.hint}</div>
      ${d.samples?.length ? `<div class="chart small"><canvas id="dyn-${k}"></canvas></div>` : ""}
    </div>`;
  }).join("")}</div></div>`;
}

const EXTRA_METRICS = [
  ["steps", "Passi totali", "", (v) => Math.round(v).toLocaleString("it-IT")],
  ["vo2_max", "VO2max", "ml/kg/min", (v) => v.toFixed(1)],
  ["sweat_loss_ml", "Sudore perso", "ml", Math.round],
  ["max_cadence", "Cadenza max", "spm", Math.round],
  ["max_speed_mps", "Passo più veloce", "/km", (v) => pace(1000 / v)],
  ["min_hr", "FC minima", "bpm", Math.round],
  ["resting_hr_bpm", "FC a riposo", "bpm", Math.round],
  ["aerobic_threshold_bpm", "Soglia aerobica", "bpm", Math.round],
  ["anaerobic_threshold_bpm", "Soglia anaerobica", "bpm", Math.round],
  ["altitude_loss_m", "Dislivello negativo", "m", Math.round],
  ["max_altitude_m", "Quota massima", "m", Math.round],
  ["min_altitude_m", "Quota minima", "m", Math.round],
  ["incline_distance_m", "Tratti in salita", "m", Math.round],
  ["decline_distance_m", "Tratti in discesa", "m", Math.round],
  ["mean_power_w", "Potenza media", "W", Math.round],
  ["max_power_w", "Potenza max", "W", Math.round],
];

function extraMetricsCard(m) {
  const rows = EXTRA_METRICS.filter(([k]) => m?.[k] != null);
  if (!rows.length) return "";
  return `<div class="card section"><h2>Altre metriche</h2>
    <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(140px,1fr))">${rows.map(([k, label, unit, f]) => kpi(label, f(m[k]), unit)).join("")}</div></div>`;
}

// ---------- attività ----------
// Tutte le sessioni (corse, camminate automatiche, allenamenti...). I dati sono pochi: li scarichiamo
// una volta e aggreghiamo qui per giorno/settimana/mese e per il calendario.
const ACT_TYPES = {
  running: { label: "Corsa", icon: "🏃" },
  treadmill: { label: "Tapis roulant", icon: "🏃" },
  walking: { label: "Camminata", icon: "🚶" },
  hiking: { label: "Escursione", icon: "🥾" },
  cycling: { label: "Ciclismo", icon: "🚴" },
  swimming: { label: "Nuoto", icon: "🏊" },
  strength: { label: "Allenamento di forza", icon: "🏋️" },
  yoga: { label: "Yoga", icon: "🧘" },
  elliptical: { label: "Ellittica", icon: "⚙️" },
  workout: { label: "Palestra", icon: "🏋️" },
  other: { label: "Altro allenamento", icon: "💪" },
};
const actType = (t) => ACT_TYPES[t] || { label: t, icon: "💪" };
const isRunType = (t) => t === "running" || t === "treadmill";

// date come chiavi "YYYY-MM-DD" (ora locale), calcoli in UTC per non soffrire dell'ora legale
const keyOf = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const kDate = (k) => new Date(Date.UTC(+k.slice(0, 4), +k.slice(5, 7) - 1, +k.slice(8, 10)));
const kStr = (d) => d.toISOString().slice(0, 10);
const addDays = (k, n) => { const d = kDate(k); d.setUTCDate(d.getUTCDate() + n); return kStr(d); };
const addMonths = (k, n) => { const d = kDate(k); d.setUTCDate(1); d.setUTCMonth(d.getUTCMonth() + n); return kStr(d); };
const weekStart = (k) => addDays(k, -((kDate(k).getUTCDay() + 6) % 7));
const monthStart = (k) => k.slice(0, 8) + "01";
const utcFmt = (opts) => new Intl.DateTimeFormat("it-IT", { ...opts, timeZone: "UTC" });
const F = {
  wdDay: utcFmt({ weekday: "short", day: "numeric" }),
  dayMonth: utcFmt({ day: "numeric", month: "short" }),
  dayMonthYear: utcFmt({ day: "numeric", month: "short", year: "numeric" }),
  monthYear: utcFmt({ month: "short", year: "2-digit" }),
  monthLong: utcFmt({ month: "long", year: "numeric" }),
  full: utcFmt({ weekday: "long", day: "numeric", month: "long", year: "numeric" }),
};

const PERIODS = {
  day: { n: 14, label: "Giorni", bucket: (k) => k, step: (k, n) => addDays(k, n),
         tick: (k) => F.wdDay.format(kDate(k)), title: (k) => F.full.format(kDate(k)) },
  week: { n: 12, label: "Settimane", bucket: weekStart, step: (k, n) => addDays(k, 7 * n),
          tick: (k) => F.dayMonth.format(kDate(k)),
          title: (k) => `${F.dayMonth.format(kDate(k))} – ${F.dayMonthYear.format(kDate(addDays(k, 6)))}` },
  month: { n: 12, label: "Mesi", bucket: monthStart, step: addMonths,
           tick: (k) => F.monthYear.format(kDate(k)), title: (k) => F.monthLong.format(kDate(k)) },
};

// durata "leggibile": 42 min, 1 h 05 min
function hm(s) {
  const m = Math.round((s || 0) / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

// stato della vista, conservato nella sessione (tab, filtro, modalità)
const actState = {
  mode: store.get("actMode", "chart"), period: store.get("actPeriod", "day"), type: store.get("actType", ""),
  offset: 0, selected: null, calMonth: null, calDay: null, short: store.get("actShort", "") === "1",
};
let actData = null;   // { list: [...attività con .key], types: [...] }
let actChart = null;

async function viewActivities() {
  actChart = null;                                          // eventuale grafico vecchio già distrutto da cleanup()
  const q = actState.short ? "?include_short=true" : "";
  const [acts, types] = await Promise.all([api(`/api/activities${q}`), api(`/api/activities/types${q}`)]);
  actData = {
    list: acts.activities.map((a) => ({ ...a, key: a.local_start.slice(0, 10) })),
    types: types.types,
  };
  if (actState.type && !actData.types.some((t) => t.type === actState.type)) actState.type = "";
  renderActivities();
}

function actFiltered() {
  return actState.type ? actData.list.filter((a) => a.exercise_type === actState.type) : actData.list;
}

function actTotals(list) {
  const t = { duration: 0, distance: 0, calories: 0, sessions: list.length };
  for (const a of list) { t.duration += a.duration_s || 0; t.distance += a.distance_m || 0; t.calories += a.calories || 0; }
  return t;
}

function metricsHtml(list, caption) {
  const t = actTotals(list);
  return `<div class="act-metrics">
    <div class="muted act-caption">${esc(caption)}</div>
    <div class="act-total">${hm(t.duration)}</div>
    <div class="act-sub">
      <div><span>Distanza</span><b>${km(t.distance)} km</b></div>
      <div><span>Calorie</span><b>${n0(t.calories)} kcal</b></div>
      <div><span>Media allenamento</span><b>${t.sessions ? hm(t.duration / t.sessions) : "–"}</b></div>
      <div><span>Sessioni</span><b>${t.sessions}</b></div>
    </div></div>`;
}

function activityListHtml(list, emptyText = "Nessuna attività in questo periodo") {
  if (!list.length) return `<p class="muted act-empty">${esc(emptyText)}</p>`;
  const days = new Map();
  for (const a of list) (days.get(a.key) || days.set(a.key, []).get(a.key)).push(a);
  return [...days].map(([k, items]) => `
    <div class="act-day">
      <div class="act-day-head"><b>${F.full.format(kDate(k))}</b><span class="muted">${hm(actTotals(items).duration)}</span></div>
      ${items.map((a) => {
        const t = actType(a.exercise_type);
        const bits = [hm(a.duration_s), a.distance_m ? `${km(a.distance_m)} km` : "", a.calories ? `${n0(a.calories)} kcal` : ""].filter(Boolean);
        return `<a class="act-item" href="#/run/${a.id}">
          <span class="act-icon">${t.icon}</span>
          <span class="act-main"><b>${esc(a.title || t.label)}</b>${a.auto_detected ? ' <span class="tag">automatica</span>' : ""}
            <span class="muted">${timeFmt.format(new Date(a.start_time))}</span></span>
          <span class="act-bits">${bits.join(" · ")}</span></a>`;
      }).join("")}
    </div>`).join("");
}

const CAL_ICON = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg>`;
const CHART_ICON = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>`;

function renderActivities() {
  if (actChart) { actChart.destroy(); charts = charts.filter((c) => c !== actChart); actChart = null; }
  if (!actData.list.length && !actState.short) {
    $view.innerHTML = `<h1>Attività</h1><div class="card empty">Nessuna attività. Reimporta l'export di Samsung Health
      o sincronizza l'app aggiornata per vedere anche camminate e allenamenti.</div>`;
    return;
  }
  const cal = actState.mode === "calendar";
  $view.innerHTML = `
    <div class="act-top">
      <h1>Attività</h1>
      <div class="act-tools">
        <select class="field" id="act-type" aria-label="Tipo di attività">
          <option value="">Tutte le attività</option>
          ${actData.types.map((t) => `<option value="${esc(t.type)}" ${t.type === actState.type ? "selected" : ""}>${actType(t.type).icon} ${esc(actType(t.type).label)} (${t.count})</option>`).join("")}
        </select>
        <label class="check" title="Mostra anche le sessioni sotto 1 minuto (avviate e annullate)"><input type="checkbox" id="act-short" ${actState.short ? "checked" : ""}> brevi</label>
        <button class="btn icon-btn" id="act-mode" title="${cal ? "Vista grafico" : "Vista calendario"}" aria-label="${cal ? "Vista grafico" : "Vista calendario"}">${cal ? CHART_ICON : CAL_ICON}</button>
      </div>
    </div>
    <div id="act-body"></div>`;
  document.getElementById("act-type").onchange = (e) => {
    actState.type = e.target.value; store.set("actType", actState.type); actState.selected = null; renderActivities();
  };
  document.getElementById("act-short").onchange = (e) => {
    actState.short = e.target.checked; store.set("actShort", actState.short ? "1" : ""); route();
  };
  document.getElementById("act-mode").onclick = () => {
    actState.mode = cal ? "chart" : "calendar"; store.set("actMode", actState.mode); renderActivities();
  };
  cal ? renderCalendar() : renderActChart();
}

// ----- vista grafico -----
function renderActChart() {
  const P = PERIODS[actState.period];
  const today = keyOf(new Date());
  const last = P.step(P.bucket(today), -actState.offset * P.n);
  const buckets = Array.from({ length: P.n }, (_, i) => P.step(last, i - P.n + 1));
  const from = buckets[0], to = P.step(last, 1);           // [from, to)
  const inWindow = actFiltered().filter((a) => a.key >= from && a.key < to);
  const sums = new Map(buckets.map((b) => [b, 0]));
  for (const a of inWindow) { const b = P.bucket(a.key); sums.set(b, sums.get(b) + (a.duration_s || 0)); }
  const values = buckets.map((b) => sums.get(b) / 60);     // minuti
  // la media conta i periodi fino a oggi, ma non quelli precedenti alla prima attività registrata
  const firstKey = actData.list.length ? P.bucket(actData.list[actData.list.length - 1].key) : today;
  const pastCount = buckets.filter((b) => b <= today && b >= firstKey).length || 1;
  const max = Math.max(...values), avg = values.reduce((x, y) => x + y, 0) / pastCount;

  const sel = actState.selected && buckets.includes(actState.selected) ? actState.selected : null;
  const shown = sel ? inWindow.filter((a) => P.bucket(a.key) === sel) : inWindow;
  const rangeLabel = `${F.dayMonth.format(kDate(from))} – ${F.dayMonthYear.format(kDate(addDays(to, -1)))}`;

  document.getElementById("act-body").innerHTML = `
    <div class="card">
      <div class="seg act-tabs" role="tablist">
        ${Object.entries(PERIODS).map(([k, p]) => `<button role="tab" data-period="${k}" aria-pressed="${k === actState.period}">${p.label}</button>`).join("")}
      </div>
      ${metricsHtml(shown, sel ? P.title(sel) : rangeLabel)}
      <div class="act-nav">
        <button class="btn small" id="act-prev" aria-label="Periodo precedente">‹</button>
        <span class="muted">Max <b>${hm(max * 60)}</b> · Media <b>${hm(avg * 60)}</b></span>
        <button class="btn small" id="act-next" aria-label="Periodo successivo" ${actState.offset === 0 ? "disabled" : ""}>›</button>
      </div>
      <div class="chart"><canvas id="act-chart"></canvas></div>
      ${sel ? `<div class="act-filter"><span class="chip">${esc(P.title(sel))}</span><button class="btn small ghost" id="act-clear">✕ tutto il periodo</button></div>` : ""}
    </div>
    <div class="card section">${activityListHtml(shown)}</div>`;

  document.querySelectorAll("[data-period]").forEach((b) => b.onclick = () => {
    actState.period = b.dataset.period; store.set("actPeriod", actState.period);
    actState.offset = 0; actState.selected = null; renderActChart();
  });
  document.getElementById("act-prev").onclick = () => { actState.offset++; actState.selected = null; renderActChart(); };
  document.getElementById("act-next").onclick = () => { actState.offset = Math.max(0, actState.offset - 1); actState.selected = null; renderActChart(); };
  const clear = document.getElementById("act-clear");
  if (clear) clear.onclick = () => { actState.selected = null; renderActChart(); };

  if (actChart) { actChart.destroy(); charts = charts.filter((c) => c !== actChart); }
  const accent = css("--accent");
  actChart = chart("act-chart", {
    type: "bar",
    data: {
      labels: buckets.map(P.tick),
      datasets: [{
        data: values, borderRadius: 6, maxBarThickness: 34,
        backgroundColor: buckets.map((b, i) => (sel && b !== sel ? accent + "44" : values[i] === max && max > 0 ? accent : accent + "bb")),
      }],
    },
    plugins: [avgMaxLines],
    options: baseChartOptions({
      onClick: (_e, els) => {
        if (!els.length) return;
        const b = buckets[els[0].index];
        actState.selected = actState.selected === b ? null : b;
        renderActChart();
      },
      onHover: (e, els) => { e.native.target.style.cursor = els.length ? "pointer" : "default"; },
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { grid: { display: false }, ticks: { color: css("--muted"), maxRotation: 0, autoSkipPadding: 8 } },
        y: { beginAtZero: true, grid: { color: css("--grid") }, border: { display: false },
             ticks: { color: css("--muted"), stepSize: niceStep(max), callback: (v) => (v >= 60 ? `${+(v / 60).toFixed(1)} h` : `${v} min`) } },
      },
      plugins: {
        legend: { display: false },
        avgMaxLines: { avg, max },
        tooltip: { displayColors: false, callbacks: {
          title: (i) => P.title(buckets[i[0].dataIndex]),
          label: (i) => {
            const b = buckets[i.dataIndex];
            const n = inWindow.filter((a) => P.bucket(a.key) === b).length;
            return `${hm(values[i.dataIndex] * 60)} · ${n} ${n === 1 ? "sessione" : "sessioni"}`;
          },
        } },
      },
    }),
  });
}

// passo dell'asse in minuti "tondi" (15 min, 30 min, 1 h, 2 h...) per avere al massimo ~5 tacche
function niceStep(maxMin) {
  return [5, 10, 15, 30, 60, 120, 180, 240, 360, 600, 1200, 2400, 6000].find((s) => maxMin / s <= 5) || 12000;
}

// plugin: linea tratteggiata della media ed etichetta del massimo
const avgMaxLines = {
  id: "avgMaxLines",
  afterDatasetsDraw(c, _args, opts) {
    const { ctx, chartArea: a, scales: { y } } = c;
    const muted = css("--muted"), text = css("--text");
    ctx.save();
    ctx.font = "600 11px system-ui, sans-serif";
    if (opts.avg > 0) {
      const py = y.getPixelForValue(opts.avg);
      ctx.strokeStyle = muted; ctx.setLineDash([4, 4]); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(a.left, py); ctx.lineTo(a.right, py); ctx.stroke();
      ctx.setLineDash([]);
      const label = `media ${hm(opts.avg * 60)}`;
      const w = ctx.measureText(label).width + 8;
      ctx.fillStyle = css("--surface"); ctx.fillRect(a.right - w, py - 15, w, 13);
      ctx.fillStyle = muted; ctx.textAlign = "right"; ctx.fillText(label, a.right - 4, py - 5);
    }
    if (opts.max > 0) {
      const meta = c.getDatasetMeta(0);
      const i = c.data.datasets[0].data.indexOf(opts.max);
      const bar = meta.data[i];
      if (bar) {
        ctx.fillStyle = text; ctx.textAlign = "center";
        ctx.fillText(`max ${hm(opts.max * 60)}`, Math.min(Math.max(bar.x, a.left + 30), a.right - 30), Math.max(bar.y - 6, a.top + 10));
      }
    }
    ctx.restore();
  },
};

// ----- vista calendario -----
function renderCalendar() {
  const today = keyOf(new Date());
  actState.calMonth ||= monthStart(today);
  if (actState.calDay === null) actState.calDay = today;
  const m = actState.calMonth, next = addMonths(m, 1);
  const inMonth = actFiltered().filter((a) => a.key >= m && a.key < next);
  const perDay = new Map();
  for (const a of inMonth) perDay.set(a.key, (perDay.get(a.key) || 0) + (a.duration_s || 0));
  const maxDay = Math.max(0, ...perDay.values());
  const level = (s) => (!s ? 0 : Math.min(4, Math.ceil((s / maxDay) * 4)));

  const lead = (kDate(m).getUTCDay() + 6) % 7;            // celle vuote prima del giorno 1 (lunedì = 0)
  const nDays = (kDate(next) - kDate(m)) / 86400000;
  const cells = Array(lead).fill(`<div></div>`);
  for (let d = 0; d < nDays; d++) {
    const k = addDays(m, d), s = perDay.get(k) || 0;
    const cls = [`lv${level(s)}`, k === today ? "today" : "", k === actState.calDay ? "sel" : "", k > today ? "future" : ""].join(" ");
    cells.push(`<button class="cal-cell ${cls}" data-day="${k}" title="${F.full.format(kDate(k))}${s ? " · " + hm(s) : ""}">${d + 1}</button>`);
  }
  const dayList = actState.calDay && actState.calDay >= m && actState.calDay < next
    ? inMonth.filter((a) => a.key === actState.calDay) : null;

  document.getElementById("act-body").innerHTML = `
    <div class="card">
      <div class="act-nav cal-nav">
        <button class="btn small" id="cal-prev" aria-label="Mese precedente">‹</button>
        <b class="cal-title">${F.monthLong.format(kDate(m))}</b>
        <button class="btn small" id="cal-next" aria-label="Mese successivo">›</button>
        <button class="btn small" id="cal-today">Oggi</button>
      </div>
      ${metricsHtml(inMonth, `Totale di ${F.monthLong.format(kDate(m))}`)}
      <div class="cal">
        ${["lun", "mar", "mer", "gio", "ven", "sab", "dom"].map((d) => `<div class="cal-wd">${d}</div>`).join("")}
        ${cells.join("")}
      </div>
      <div class="cal-legend muted">meno <i class="lv0"></i><i class="lv1"></i><i class="lv2"></i><i class="lv3"></i><i class="lv4"></i> più</div>
    </div>
    <div class="card section">
      ${dayList ? activityListHtml(dayList, `Nessuna attività ${actState.calDay === today ? "oggi" : "il " + F.dayMonth.format(kDate(actState.calDay))}`)
                : `<p class="muted act-empty">Tocca un giorno per vederne le attività</p>`}
    </div>`;

  const go = (month, day = null) => { actState.calMonth = month; actState.calDay = day ?? ""; renderCalendar(); };
  document.getElementById("cal-prev").onclick = () => go(addMonths(m, -1));
  document.getElementById("cal-next").onclick = () => go(addMonths(m, 1));
  document.getElementById("cal-today").onclick = () => go(monthStart(today), today);
  document.querySelectorAll("[data-day]").forEach((b) => b.onclick = () => { actState.calDay = b.dataset.day; renderCalendar(); });
}

// ---------- pasti ----------
// le scritture (analisi AI, salvataggi) richiedono INGEST_TOKEN: lo chiediamo una volta e lo ricordiamo
const TOKEN_KEY = "ingestToken";
function getToken() { try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (_) { return ""; } }
function setToken(t) { try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); } catch (_) {} }

// riquadri nella pagina invece di prompt/confirm/alert, che alcuni browser integrati (es. VS Code) non supportano.
// Risolve con il testo inserito (se input), true per OK, false/"" per Annulla.
function modal({ title, html, input = false, cancel = true, ok = "OK", type = "password", value = "", placeholder = "" }) {
  return new Promise((resolve) => {
    const box = document.createElement("div");
    box.className = "modal-bg";
    box.innerHTML = `
      <form class="card modal">
        <b>${esc(title)}</b>
        ${html ? `<p class="muted">${html}</p>` : ""}
        ${input ? `<input class="field" type="${type}" autocomplete="off" required value="${esc(value)}" placeholder="${esc(placeholder)}">` : ""}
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
// messaggio breve in basso, che sparisce da solo (ok=false: errore, resta un po' di più)
function toast(text, ok = true) {
  const el = document.createElement("div");
  el.className = `toast${ok ? "" : " bad"}`;
  el.setAttribute("role", "status");
  el.textContent = text;
  document.body.appendChild(el);
  const ms = ok ? 2600 : 5000;
  setTimeout(() => el.classList.add("out"), ms);
  setTimeout(() => el.remove(), ms + 500);
}

/** Velo con messaggio durante un'operazione lunga; restituisce la funzione che lo toglie. */
function busyOverlay(text) {
  const box = document.createElement("div");
  box.className = "modal-bg";
  box.innerHTML = `<div class="card modal busy" role="status" aria-live="polite"><span class="spinner" aria-hidden="true"></span><b>${esc(text)}</b></div>`;
  document.body.appendChild(box);
  return () => box.remove();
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

// configurazione del server, letta una volta: dice anche se da questa rete serve il token
let configPromise = null;
const appConfig = () => (configPromise ||= fetch("/api/config").then((r) => r.json()).catch(() => ({ token_required: true })));
let tokenForced = false;                    // il server ha risposto 401 anche se diceva che il token non serviva

async function authFetch(path, opts = {}, retry = true) {
  const needed = tokenForced || (await appConfig()).token_required !== false;
  let token = getToken();
  if (needed && !token) {
    token = await askToken(!retry);
    if (!token) throw new Error("Token mancante");
    setToken(token);
  }
  const headers = { ...(opts.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const r = await fetch(path, { ...opts, headers });
  if (r.status === 401) {
    setToken("");
    tokenForced = true;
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

// legge una risposta NDJSON (una riga JSON per evento) man mano che arriva
async function readNdjson(response, handle) {
  const reader = response.body.getReader(), dec = new TextDecoder();
  let buf = "";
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
}

const MACROS = ["calories", "protein", "carbs", "fat", "fiber"];
const MEAL_TYPES = ["colazione", "pranzo", "spuntino", "cena"];
const n0 = (v) => (v == null ? "–" : Math.round(v).toLocaleString("it-IT"));
const n1 = (v) => (v == null ? "–" : (Math.round(v * 10) / 10).toLocaleString("it-IT"));
const qty = (amount, unit) => `${n1(amount)} ${unit}`;
// quantità di una voce: «1 pz (≈118 g)», «30 g (stimato)», «200 g»
function qtyLabel(i) {
  const grams = i.unit !== "g" && i.amount_g && i.kind !== "supplement" ? ` <span class="muted">(≈${n0(i.amount_g)} g)</span>` : "";
  const est = i.unit === "g" && i.estimated_amount ? ' <span class="muted">(stimato)</span>' : "";
  return `${qty(i.amount, i.unit)}${grams}${est}`;
}
const dayFmt = new Intl.DateTimeFormat("it-IT", { weekday: "long", day: "numeric", month: "long" });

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
    estimated_amount: !!f.estimated_amount, food_group: f.food_group || "",
    g_per_unit: amount ? amountG / amount : 0,
    ...Object.fromEntries(MACROS.map((m) => [`base_${m}_100g`, Number(f[`base_${m}_100g`]) || 0])),
  };
}
const itemValue = (it, m) => (it[`base_${m}_100g`] * it.amount_g) / 100;

function renderPreview() {
  const $p = document.getElementById("preview");
  if (!$p) return;
  if (!foodDraft) { $p.innerHTML = ""; return; }
  const meals = foodDraft.meals.filter((m) => m.items.length);
  if (!meals.length) {
    $p.innerHTML = `<p class="muted">Nessun alimento riconosciuto.</p>
      <div class="actions"><button class="btn" id="cancel-meal">Chiudi</button></div>`;
    document.getElementById("cancel-meal").onclick = () => { foodDraft = null; closeAnalysis(); renderPreview(); };
    return;
  }
  const totals = (items) => Object.fromEntries(MACROS.map((m) => [m, items.reduce((a, it) => a + itemValue(it, m), 0)]));
  const table = (meal, mi) => {
    const tot = totals(meal.items);
    return `<div class="draft-meal">
      <div class="draft-head">
        <span class="draft-when">
          <select class="field" data-type="${mi}" aria-label="Tipo di pasto">
            ${MEAL_TYPES.map((t) => `<option value="${t}"${t === meal.meal_type ? " selected" : ""}>${t}</option>`).join("")}
          </select>
          <input class="field" type="datetime-local" value="${esc(meal.eaten_at)}" data-at="${mi}" aria-label="Giorno e ora" required>
          <span class="muted">${n0(tot.calories)} kcal</span></span>
        ${foodDraft.meals.length > 1 ? `<button class="btn ghost small" data-del-meal="${mi}" title="Togli questo pasto">✕</button>` : ""}
      </div>
      <div class="table-wrap" style="margin:0"><table class="items">
      <thead><tr><th>Alimento</th><th>Quantità</th><th>kcal</th><th>P</th><th>C</th><th>G</th><th class="hide-sm">Fibre</th><th></th></tr></thead>
      <tbody>${meal.items.map((it, i) => `
        <tr>
          <td>${esc(it.name)}${it.brand ? ` <span class="muted">· ${esc(it.brand)}</span>` : ""}
            ${it.kind === "supplement" ? '<span class="tag">integratore</span>' : ""}
            ${it.source === "catalog" ? '<span class="tag">catalogo</span>' : ""}
            ${it.estimated_amount ? `<span class="tag" title="${n0(it.amount_g)} g stimati">stimato</span>` : ""}</td>
          <td><input class="field" type="number" min="0" step="any" value="${it.amount}" data-m="${mi}" data-i="${i}"> ${esc(it.unit)}${it.unit !== "g" && it.kind !== "supplement" && it.amount_g ? ` <span class="muted">≈${n0(it.amount_g)} g</span>` : ""}</td>
          <td>${n0(itemValue(it, "calories"))}</td><td>${n1(itemValue(it, "protein"))}</td>
          <td>${n1(itemValue(it, "carbs"))}</td><td>${n1(itemValue(it, "fat"))}</td>
          <td class="hide-sm">${n1(itemValue(it, "fiber"))}</td>
          <td><button class="btn ghost small" data-del="${i}" data-m="${mi}" title="Togli">✕</button></td>
        </tr>`).join("")}</tbody>
      <tfoot><tr><td>Totale</td><td></td><td>${n0(tot.calories)}</td><td>${n1(tot.protein)}</td>
        <td>${n1(tot.carbs)}</td><td>${n1(tot.fat)}</td><td class="hide-sm">${n1(tot.fiber)}</td><td></td></tr></tfoot>
      </table></div></div>`;
  };
  const n = meals.length;
  $p.innerHTML = `${foodDraft.meals.map(table).join("")}
    <p class="muted draft-note">Tipo, giorno e ora li ha dedotti dal testo: correggili qui sopra prima di salvare.</p>
    <div class="actions">
      <button class="btn" id="cancel-meal">Annulla</button>
      <button class="btn primary" id="save-meal">${n > 1 ? `Salva ${n} pasti` : "Salva pasto"}</button>
    </div>`;

  $p.querySelectorAll("input[data-i]").forEach((inp) => inp.addEventListener("change", () => {
    const it = foodDraft.meals[inp.dataset.m].items[inp.dataset.i];
    it.amount = Math.max(0, Number(inp.value) || 0);
    it.amount_g = it.unit === "g" ? it.amount : it.unit === "mg" ? it.amount / 1000 : it.amount * it.g_per_unit;
    if (it.unit === "g") it.estimated_amount = false;
    draftChanged();
    renderPreview();
  }));
  $p.querySelectorAll("[data-type]").forEach((sel) => sel.addEventListener("change", () => {
    foodDraft.meals[sel.dataset.type].meal_type = sel.value;
    draftChanged();
  }));
  $p.querySelectorAll("[data-at]").forEach((inp) => inp.addEventListener("change", () => {
    if (!inp.value) { inp.value = foodDraft.meals[inp.dataset.at].eaten_at; return; }   // campo svuotato: torna com'era
    foodDraft.meals[inp.dataset.at].eaten_at = inp.value;
    draftChanged();
  }));
  $p.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => {
    const meal = foodDraft.meals[b.dataset.m];
    meal.items.splice(Number(b.dataset.del), 1);
    if (!meal.items.length && foodDraft.meals.length > 1) foodDraft.meals.splice(Number(b.dataset.m), 1);
    draftChanged();
    renderPreview();
  }));
  $p.querySelectorAll("[data-del-meal]").forEach((b) => b.addEventListener("click", () => {
    foodDraft.meals.splice(Number(b.dataset.delMeal), 1);
    draftChanged();
    renderPreview();
  }));
  document.getElementById("cancel-meal").onclick = () => { foodDraft = null; closeAnalysis(); renderPreview(); };
  document.getElementById("save-meal").onclick = saveMeal;
}

async function saveMeal() {
  const btn = document.getElementById("save-meal");
  btn.disabled = true;
  const todo = foodDraft.meals.filter((m) => m.items.length);
  const done = [];
  try {
    for (const m of todo) {
      await postJson("/api/meals", {
        eaten_at: m.eaten_at, meal_type: m.meal_type, raw_text: m.text,
        items: m.items.map(({ g_per_unit, ...it }) => it),
      });
      done.push(m);
    }
    foodDraft = null;
    closeAnalysis();
    document.getElementById("meal-text").value = "";
    await route();
    if (done.length > 1) toast(`✓ ${done.length} pasti salvati`);
  } catch (e) {
    foodDraft.meals = foodDraft.meals.filter((m) => !done.includes(m));   // non risalvare quelli già fatti
    draftChanged();
    renderPreview();
    alertBox("Salvataggio non riuscito", `${done.length ? `${done.length} pasti salvati, gli altri no: ` : ""}${e.message}`);
  }
}

function addStep($steps, ev) {
  const div = document.createElement("div");
  div.className = `step ${ev.level || ""}`;
  div.innerHTML = `<span class="t">${ev.t != null ? `+${Number(ev.t).toFixed(1)}s` : ""}</span>${esc(ev.icon || "")} ${esc(ev.text)}`;
  $steps.appendChild(div);
  $steps.scrollTop = $steps.scrollHeight;
}

// L'analisi gira sul server (FoodAnalysis): qui si legge a intervalli, quindi ricaricando la pagina o cambiando
// scheda non si perde. Anche la bozza modificata nell'anteprima viene salvata sul server.
const foodJob = { id: null, n: 0, gen: 0, saveTimer: null };

function draftChanged() {
  if (!foodJob.id || !foodDraft) return;
  clearTimeout(foodJob.saveTimer);
  const id = foodJob.id, draft = foodDraft;
  foodJob.saveTimer = setTimeout(() => {
    sendJson("PUT", `/api/food/analyses/${id}/draft`, { draft }).catch(() => {});
  }, 500);
}

function closeAnalysis() {
  clearTimeout(foodJob.saveTimer);
  const id = foodJob.id;
  foodJob.id = null;
  foodJob.gen++;
  if (id) authFetch(`/api/food/analyses/${id}/close`, { method: "POST" }).catch(() => {});
}

function draftFromResult(a) {
  if (a.draft) return a.draft;
  const meals = a.result.meals.map((m) => ({ meal_type: m.meal_type, eaten_at: m.eaten_at, text: m.text, items: m.foods.map(draftItem) }))
    .sort((x, y) => String(x.eaten_at || "").localeCompare(String(y.eaten_at || "")));
  return { text: a.query, meals };
}

// mostra lo stato di un'analisi (passi nuovi, anteprima o errore) e continua a leggerla finché è in corso
function showAnalysis(a, gen) {
  const $steps = document.getElementById("steps"), $btn = document.getElementById("analyze");
  if (!$steps || gen !== foodJob.gen) return;                 // pagina cambiata o analisi sostituita
  $steps.hidden = false;
  a.steps.forEach((ev) => addStep($steps, ev));
  foodJob.n = a.n_steps;
  const running = a.status === "running";
  $steps.classList.toggle("running", running);
  if ($btn) $btn.disabled = running || !$btn.dataset.enabled;
  if (running) {
    setTimeout(() => pollAnalysis(gen), 800);
  } else if (a.status === "done") {
    const t = a.result.t;
    if (!foodDraft || foodDraft._job !== a.id) {
      foodDraft = { ...draftFromResult(a), _job: a.id };
    }
    const nItems = foodDraft.meals.reduce((x, m) => x + m.items.length, 0);
    if (!$steps.querySelector(".step.done")) {
      addStep($steps, { icon: "✅", text: `Fatto: ${foodDraft.meals.length > 1 ? `${foodDraft.meals.length} pasti, ` : ""}${nItems} voci da controllare qui sotto`, level: "ok done", t });
    }
    renderPreview();
  } else if (a.status === "error") {
    addStep($steps, { icon: "❌", text: a.error || "Analisi non riuscita", level: "error" });
    closeAnalysis();                                           // l'errore si è visto: non riproporlo al prossimo caricamento
  }
}

async function pollAnalysis(gen) {
  if (gen !== foodJob.gen || !foodJob.id || !document.getElementById("steps")) return;
  try {
    const a = await (await authFetch(`/api/food/analyses/${foodJob.id}?after=${foodJob.n}`)).json();
    showAnalysis(a, gen);
  } catch (e) {
    if (gen === foodJob.gen) setTimeout(() => pollAnalysis(gen), 3000);   // server momentaneamente irraggiungibile: riprova
  }
}

// all'apertura della pagina: riprende l'analisi aperta sul server, se c'è
async function resumeAnalysis() {
  let a = null;
  try { a = (await (await authFetch("/api/food/analyses/current")).json()).analysis; } catch (_) { return; }
  if (!a || !document.getElementById("steps")) return;
  if (foodJob.id !== a.id) foodDraft = null;
  foodJob.id = a.id;
  foodJob.n = 0;
  const gen = ++foodJob.gen;
  document.getElementById("meal-text").value = a.query;
  document.getElementById("steps").innerHTML = "";
  showAnalysis(a, gen);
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
  const gen = ++foodJob.gen;
  try {
    const a = await (await postJson("/api/food/analyses", { query: text })).json();
    if (gen !== foodJob.gen) return;
    foodJob.id = a.id;
    foodJob.n = 0;
    showAnalysis(a, gen);
  } catch (e) {
    addStep($steps, { icon: "❌", text: e.message, level: "error" });
    $steps.classList.remove("running");
    $btn.disabled = false;
  }
}

// voce: dettatura del browser dove è permessa (HTTPS/localhost), altrimenti registratore del telefono + Gemini
let recognition = null, recorder = null;
function setupVoice() {
  const $mic = document.getElementById("mic"), $file = document.getElementById("audio-file");
  const $text = document.getElementById("meal-text");
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const append = (t) => { $text.value = [$text.value.trim(), t.trim()].filter(Boolean).join(" "); };

  const canRecord = window.isSecureContext && navigator.mediaDevices?.getUserMedia && window.MediaRecorder;

  // registrazione dentro la pagina (browser senza dettatura, o dettatura non disponibile), trascritta da Gemini
  async function record() {
    if (recorder) { recorder.stop(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch (_) { $file.click(); return; }                                  // microfono negato: app di registrazione
    const mime = ["audio/ogg;codecs=opus", "audio/mp4", "audio/webm;codecs=opus", "audio/webm"]
      .find((m) => MediaRecorder.isTypeSupported(m));
    const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined), chunks = [];
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    rec.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      recorder = null;
      $mic.classList.remove("rec");
      $mic.title = "Detta il pasto";
      const type = (rec.mimeType || mime || "audio/webm").split(";")[0];
      if (chunks.length) transcribe(new File(chunks, `pasto.${type.split("/")[1]}`, { type }));
    };
    recorder = rec;
    rec.start();
    $mic.classList.add("rec");
    $mic.title = "Tocca di nuovo per fermare";
    toast("🎙️ Registro: tocca di nuovo 🎤 per fermare");
  }

  $mic.onclick = () => {
    if (recorder) { recorder.stop(); return; }
    if (!(SR && window.isSecureContext)) { canRecord ? record() : $file.click(); return; }
    if (recognition) { recognition.stop(); return; }
    const base = $text.value.trim();
    recognition = new SR();
    recognition.lang = "it-IT";
    recognition.interimResults = true;
    recognition.onresult = (e) => {
      const t = Array.from(e.results).map((r) => r[0].transcript).join(" ");
      $text.value = [base, t.trim()].filter(Boolean).join(" ");
    };
    recognition.onerror = (e) => {
      if (e.error === "not-allowed") $file.click();
      else if (["network", "service-not-allowed", "language-not-supported"].includes(e.error) && canRecord) record();
    };
    recognition.onend = () => { recognition = null; $mic.classList.remove("rec"); };
    $mic.classList.add("rec");
    recognition.start();
  };

  $file.onchange = () => {
    const f = $file.files[0];
    $file.value = "";
    if (f) transcribe(f);
  };

  async function transcribe(f) {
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
      <button class="btn ghost small" data-save-meal="${m.id}" title="Salva tra i miei pasti">☆</button>
      <button class="btn ghost small" data-edit-meal="${m.id}" title="Modifica pasto">✏️</button>
      <button class="btn ghost small" data-del-meal="${m.id}" title="Elimina pasto">🗑</button>
    </div>
    ${m.raw_text ? `<div class="meal-text">“${esc(m.raw_text)}”</div>` : ""}
    <ul>${m.items.map((i) => `<li>${esc(i.name)}${i.brand ? ` <span class="muted">· ${esc(i.brand)}</span>` : ""}
      — ${qtyLabel(i)}
      ${i.kind === "supplement" ? '<span class="chip">integratore</span>' : ""}
      <span class="muted">· ${n0(i.calories)} kcal · P ${n1(i.protein)} · C ${n1(i.carbs)} · G ${n1(i.fat)} · F ${n1(i.fiber)}</span></li>`).join("")}</ul>
  </div>`;
}

// ---------- modifica di un pasto salvato ----------
const sendJson = (method, path, body) => authFetch(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function gramsFor(it, amount) {
  if (it.unit === "g") return amount;
  if (it.unit === "mg") return amount / 1000;
  return amount * (it.amount ? it.amount_g / it.amount : 0);
}

function openMealEditor($meal, meal) {
  // copia di lavoro: niente viene salvato finché non si preme Salva
  const ed = {
    // newBase: valori per 100 g modificabili (es. fibre mancanti nel DB), salvati solo se cambiano
    items: meal.items.map((i) => ({ ...i, newAmount: i.amount, newName: i.name, removed: false, open: false,
                                    newBase: Object.fromEntries(MACROS.map((m) => [m, i[`base_${m}_100g`] || 0])) })),
    added: [],
  };
  const kcal = (it, amount) => (it.newBase.calories || 0) * gramsFor(it, amount) / 100;
  const original = $meal.innerHTML;
  const LABELS = { calories: "kcal", protein: "P", carbs: "C", fat: "G", fiber: "Fibre" };
  const changedBase = (it) => Object.fromEntries(MACROS.filter((m) => it.newBase[m] !== (it[`base_${m}_100g`] || 0))
    .map((m) => [`base_${m}_100g`, it.newBase[m]]));

  const render = () => {
    const rows = ed.items.map((it, i) => `
      <tr class="${it.removed ? "removed" : ""}">
        <td><input class="field item-name" value="${esc(it.newName)}" maxlength="200" data-name="${i}" aria-label="Nome" title="Rinomina" ${it.removed ? "disabled" : ""}>${it.brand ? ` <span class="muted">· ${esc(it.brand)}</span>` : ""}</td>
        <td><input class="field" type="number" min="0" step="any" value="${it.newAmount}" data-amount="${i}" ${it.removed ? "disabled" : ""}> ${esc(it.unit)}</td>
        <td>${n0(kcal(it, it.newAmount))}</td>
        <td class="acts"><button type="button" class="btn ghost small" data-values="${i}" title="Valori per 100 g" ${it.removed ? "disabled" : ""}>${Object.keys(changedBase(it)).length ? "100 g ✱" : "100 g"}</button>
          <button type="button" class="btn ghost small" data-remove="${i}" title="${it.removed ? "Ripristina" : "Togli"}">${it.removed ? "↩" : "✕"}</button></td>
      </tr>${it.open && !it.removed ? `
      <tr class="per100"><td colspan="4"><div class="per100-grid"><span class="muted">Per 100 g:</span>
        ${MACROS.map((m) => `<label>${LABELS[m]} <input class="field" type="number" min="0" max="${m === "calories" ? 950 : 100}" step="any" value="${it.newBase[m]}" data-base="${i}:${m}"></label>`).join("")}
      </div></td></tr>` : ""}`).join("");
    const added = ed.added.map((it, i) => `
      <tr>
        <td><input class="field item-name" value="${esc(it.name)}" maxlength="200" data-new-name="${i}" aria-label="Nome" title="Rinomina">${it.brand ? ` <span class="muted">· ${esc(it.brand)}</span>` : ""} <span class="tag">nuovo</span></td>
        <td><input class="field" type="number" min="0" step="any" value="${it.amount}" data-new-amount="${i}"> ${esc(it.unit)}</td>
        <td>${n0(itemValue(it, "calories"))}</td>
        <td><button type="button" class="btn ghost small" data-new-remove="${i}" title="Togli">✕</button></td>
      </tr>`).join("");
    const cur = { time: $meal.querySelector("[name=eaten_at]")?.value, type: $meal.querySelector("[name=meal_type]")?.value,
                  text: $meal.querySelector("[name=add_text]")?.value || "" };
    $meal.innerHTML = `<form class="meal-edit">
      <div class="food-controls" style="margin-top:0">
        <input class="field" type="datetime-local" name="eaten_at" value="${cur.time || localInputValue(new Date(meal.eaten_at))}" required>
        <select class="field" name="meal_type">
          <option value="">(nessun tipo)</option>
          ${MEAL_TYPES.map((t) => `<option value="${t}"${t === (cur.type ?? meal.meal_type) ? " selected" : ""}>${t}</option>`).join("")}
        </select>
      </div>
      <div class="table-wrap" style="margin:8px 0 0"><table class="items">
        <thead><tr><th>Alimento</th><th>Quantità</th><th>kcal</th><th></th></tr></thead>
        <tbody>${rows}${added}</tbody>
      </table></div>
      <div class="add-row">
        <input class="field" name="add_text" placeholder="Aggiungi alimenti: es. 30 g di parmigiano" value="${esc(cur.text)}">
        <button type="button" class="btn" data-analyze>Cerca</button>
      </div>
      <div class="steps" hidden></div>
      <div class="actions">
        <button type="button" class="btn" data-cancel>Annulla</button>
        <button class="btn primary">Salva</button>
      </div>
    </form>`;

    $meal.querySelectorAll("[data-amount]").forEach((inp) => inp.addEventListener("change", () => {
      ed.items[inp.dataset.amount].newAmount = Math.max(0, Number(inp.value) || 0); render();
    }));
    // il nome si salva nella copia di lavoro senza ridisegnare, così il cursore resta nel campo
    $meal.querySelectorAll("[data-name]").forEach((inp) => inp.addEventListener("input", () => { ed.items[inp.dataset.name].newName = inp.value; }));
    $meal.querySelectorAll("[data-new-name]").forEach((inp) => inp.addEventListener("input", () => { ed.added[inp.dataset.newName].name = inp.value; }));
    $meal.querySelectorAll("[data-values]").forEach((b) => b.addEventListener("click", () => {
      const it = ed.items[b.dataset.values]; it.open = !it.open; render();
    }));
    $meal.querySelectorAll("[data-base]").forEach((inp) => inp.addEventListener("change", () => {
      const [i, m] = inp.dataset.base.split(":");
      ed.items[i].newBase[m] = Math.min(Number(inp.max), Math.max(0, Number(inp.value) || 0)); render();
    }));
    $meal.querySelectorAll("[data-remove]").forEach((b) => b.addEventListener("click", () => {
      const it = ed.items[b.dataset.remove]; it.removed = !it.removed; render();
    }));
    $meal.querySelectorAll("[data-new-amount]").forEach((inp) => inp.addEventListener("change", () => {
      const it = ed.added[inp.dataset.newAmount];
      const amount = Math.max(0, Number(inp.value) || 0);
      it.amount_g = it.unit === "g" ? amount : it.unit === "mg" ? amount / 1000 : amount * it.g_per_unit;
      it.amount = amount; render();
    }));
    $meal.querySelectorAll("[data-new-remove]").forEach((b) => b.addEventListener("click", () => { ed.added.splice(Number(b.dataset.newRemove), 1); render(); }));
    $meal.querySelector("[data-cancel]").onclick = () => { $meal.innerHTML = original; bindMealButtons($meal); };
    $meal.querySelector("[data-analyze]").onclick = analyzeMore;
    $meal.querySelector("[name=add_text]").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); analyzeMore(); } });
    $meal.querySelector("form").onsubmit = save;
  };

  async function analyzeMore() {
    const $text = $meal.querySelector("[name=add_text]"), $btn = $meal.querySelector("[data-analyze]");
    const text = $text.value.trim();
    if (text.length < 3) { $text.focus(); return; }
    const $steps = $meal.querySelector(".steps");
    $btn.disabled = true; $steps.hidden = false; $steps.innerHTML = ""; $steps.classList.add("running");
    let found = null, failed = null;
    try {
      const r = await postJson("/api/food/analyze", { query: text });
      await readNdjson(r, (ev) => {
        if (ev.type === "step") addStep($steps, ev);
        else if (ev.type === "error") failed = ev.detail;
        else if (ev.type === "result") found = ev.foods;
      });
    } catch (e) { failed = e.message; }
    if (found && found.length) {
      ed.added.push(...found.map(draftItem));
      render();                                              // ridisegna: il testo cercato resta nel campo
      $meal.querySelector("[name=add_text]").value = "";
    } else {
      $steps.classList.remove("running");
      addStep($steps, { icon: "❌", text: failed || "Nessun alimento riconosciuto", level: "error" });
      $btn.disabled = false;
    }
  }

  async function save(e) {
    e.preventDefault();
    const $form = e.target, $save = $form.querySelector(".primary");
    const kept = ed.items.filter((i) => !i.removed);
    if (!kept.length && !ed.added.length) {
      if (!(await modal({ title: "Eliminare il pasto?", html: "Hai tolto tutte le voci: il pasto verrà eliminato.", ok: "Elimina" }))) return;
      try { await authFetch(`/api/meals/${meal.id}`, { method: "DELETE" }); await route(); } catch (err) { alertBox("Errore", err.message); }
      return;
    }
    const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
    if ([...kept.map((i) => i.newName), ...ed.added.map((i) => i.name)].some((n) => !clean(n))) {
      alertBox("Nome mancante", "Ogni alimento deve avere un nome.");
      return;
    }
    ed.added.forEach((it) => { it.name = clean(it.name); });
    $save.disabled = true;
    try {
      await sendJson("PATCH", `/api/meals/${meal.id}`, { eaten_at: $form.eaten_at.value, meal_type: $form.meal_type.value || null });
      // prima le aggiunte e poi le eliminazioni: il pasto non resta mai senza voci a metà salvataggio
      if (ed.added.length) await postJson(`/api/meals/${meal.id}/items`, { items: ed.added.map(({ g_per_unit, ...it }) => it) });
      for (const it of kept) {
        const body = { ...changedBase(it), ...(it.newAmount !== it.amount ? { amount: it.newAmount, amount_g: gramsFor(it, it.newAmount) } : {}),
                       ...(clean(it.newName) !== it.name ? { name: clean(it.newName) } : {}) };
        if (Object.keys(body).length) await sendJson("PATCH", `/api/meal-items/${it.id}`, body);
      }
      for (const it of ed.items.filter((i) => i.removed)) await authFetch(`/api/meal-items/${it.id}`, { method: "DELETE" });
      await route();
    } catch (err) {
      $save.disabled = false;
      alertBox("Salvataggio non riuscito", err.message);
    }
  }

  render();
}

let mealsById = new Map();
function bindMealButtons($root) {
  $root.querySelectorAll("[data-del-meal]").forEach((b) => b.addEventListener("click", async () => {
    if (!(await confirmBox("Eliminare questo pasto?"))) return;
    try { await authFetch(`/api/meals/${b.dataset.delMeal}`, { method: "DELETE" }); await route(); }
    catch (e) { alertBox("Errore", e.message); }
  }));
  $root.querySelectorAll("[data-save-meal]").forEach((b) => b.addEventListener("click", async () => {
    const meal = mealsById.get(Number(b.dataset.saveMeal));
    if (!meal) return;
    const t = new Date(meal.eaten_at);
    const def = `${(meal.meal_type || "pasto").replace(/^./, (c) => c.toUpperCase())} del ${shortDate.format(t)}`;
    const name = await modal({ title: "Salva tra i miei pasti", html: "Lo ritrovi in <b>I miei pasti</b>, pronto da registrare con un tocco.",
                               input: true, type: "text", value: def, ok: "Salva" });
    if (!name) return;
    try { await postJson(`/api/meals/${meal.id}/save-as`, { name }); toast("✓ Salvato tra i miei pasti"); }
    catch (e) { alertBox("Errore", e.message); }
  }));
  $root.querySelectorAll("[data-edit-meal]").forEach((b) => b.addEventListener("click", () => {
    const meal = mealsById.get(Number(b.dataset.editMeal));
    if (meal) openMealEditor(b.closest(".meal"), meal);
  }));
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
    ms.sort((a, b) => a.local_time.localeCompare(b.local_time));     // giorni dal più recente, pasti in ordine di orario
    const tot = Object.fromEntries(MACROS.map((k) => [k, ms.reduce((a, m) => a + m.totals[k], 0)]));
    return `<div class="card day">
      <div class="day-head"><b>${dayFmt.format(new Date(`${day}T12:00`))}</b>
        <span class="muted">${n0(tot.calories)} kcal · P ${n0(tot.protein)} g · C ${n0(tot.carbs)} g · G ${n0(tot.fat)} g · fibre ${n0(tot.fiber)} g</span></div>
      ${ms.map(mealHtml).join("")}
    </div>`;
  }).join("");
}

const FOOD_TABS = [["", "Registro"], ["saved", "I miei pasti"], ["stats", "Analisi"]];
function foodHeader(tab, sub) {
  return `<h1>Pasti</h1>
    <div class="seg gym-tabs" role="tablist">${FOOD_TABS.map(([k, l]) => `<a role="tab" href="#/food${k ? "/" + k : ""}" aria-pressed="${k === tab}">${l}</a>`).join("")}</div>
    ${sub ? `<p class="sub">${sub}</p>` : ""}`;
}

// tipo di pasto dall'ora, come guess_meal_type sul server
function guessMealType(d = new Date()) {
  const h = d.getHours() + d.getMinutes() / 60;
  return h < 10.5 ? "colazione" : h < 15 ? "pranzo" : h < 18.5 ? "spuntino" : "cena";
}
const doseLabel = (c) => (c.default_amount ? qty(c.default_amount, c.default_unit) : "");

// integratori di oggi: quelli presi, e quelli del catalogo da registrare con un tocco (dose fissa, pasto dell'ora)
function supplementsCardHtml(today, catalog) {
  const supps = catalog.items.filter((c) => c.kind === "supplement");
  const taken = new Set(catalog.taken_today || []);
  const extra = today.supplements.filter((s) => !s.catalog_id || !supps.some((c) => c.id === s.catalog_id));
  if (!supps.length && !extra.length) return "";
  const amountOf = (c) => today.supplements.filter((s) => s.catalog_id === c.id).map((s) => qty(s.amount, s.unit)).join(" + ");
  return `<div class="card" id="supp-card"><h2>Integratori di oggi</h2>
    <div class="chips">
      ${supps.map((c) => taken.has(c.id)
        ? `<button class="chip" data-dose="${c.id}" title="Cambia la dose di oggi">✓ ${esc(c.name)} ${esc(amountOf(c))}</button>`
        : `<button class="chip todo" data-take="${c.id}" title="Registra ${esc(c.name)}${c.default_amount ? ` (${esc(doseLabel(c))})` : ""}">+ ${esc(c.name)}${c.default_amount ? ` ${esc(doseLabel(c))}` : ""}</button>`).join("")}
      ${extra.map((s) => `<span class="chip">✓ ${esc(s.name)} ${qty(s.amount, s.unit)}</span>`).join("")}
    </div>
    ${supps.length ? `<p class="muted draft-note">Tocca un integratore per registrarlo scegliendo pasto, giorno e dose; tocca uno già preso per cambiare la dose di oggi. Dosi e nuovi integratori in <a href="#/food/saved">I miei pasti</a>.</p>` : ""}
  </div>`;
}

const MASS_UNITS = new Set(["g", "mg", "mcg", "µg", "microgrammi", "ml", "ui"]);

/** Popup con −/+ per la dose di oggi (nell'unità del catalogo), fino a zero. Risolve con il numero o null. */
function doseDialog(c, current) {
  const unit = c.default_unit || "";
  const step = MASS_UNITS.has(unit.trim().toLowerCase()) ? (c.default_amount || 1) : 1;
  return new Promise((resolve) => {
    const box = document.createElement("div");
    box.className = "modal-bg";
    box.innerHTML = `<form class="card modal dose-form">
      <b>${esc(c.name)} oggi</b>
      <div class="dose-stepper">
        <button type="button" class="btn" data-step="-1" aria-label="Meno">−</button>
        <input class="field" type="number" name="amount" min="0" step="any" value="${+current.toFixed(2)}" aria-label="Dose in ${esc(unit)}">
        <button type="button" class="btn" data-step="1" aria-label="Più">+</button>
      </div>
      <p class="muted dose-unit">${esc(unit)}${c.default_amount ? ` · dose fissa ${esc(doseLabel(c))}` : ""}</p>
      <div class="actions"><button type="button" class="btn" data-cancel>Annulla</button><button class="btn primary" data-ok>Salva</button></div>
    </form>`;
    const $f = box.querySelector("form"), $in = $f.amount, $ok = box.querySelector("[data-ok]");
    const sync = () => { $ok.textContent = Number($in.value) > 0 ? "Salva" : "Togli"; };
    const done = (v) => { box.remove(); resolve(v); };
    box.querySelectorAll("[data-step]").forEach((b) => b.onclick = () => {
      $in.value = +Math.max(0, (Number($in.value) || 0) + Number(b.dataset.step) * step).toFixed(2);
      sync();
    });
    $in.oninput = sync;
    box.querySelector("[data-cancel]").onclick = () => done(null);
    box.onclick = (e) => { if (e.target === box) done(null); };
    $f.onsubmit = (e) => { e.preventDefault(); done(Math.max(0, Number($in.value) || 0)); };
    document.body.appendChild(box);
    sync();
    $in.focus();
  });
}

function bindSupplementChips($root, catalog, today) {
  const byId = (id) => catalog.items.find((x) => x.id === Number(id));
  // da prendere: come in I miei pasti → Integratori (pasto, giorno, ora, dose)
  $root.querySelectorAll("[data-take]").forEach((b) => b.addEventListener("click", async () => {
    const c = byId(b.dataset.take);
    if (!c) return;
    const def = c.default_amount || (c.default_unit === "g" ? 100 : "");
    const where = await logDialog({ title: `Registra ${c.name}`, amount: def, unit: c.default_unit });
    if (!where) return;
    try { await logAndReport(`/api/food/catalog/${c.id}/apply`, where, c.name); await route(true); }
    catch (e) { alertBox("Registrazione non riuscita", e.message); }
  }));
  // già preso: −/+ sulla dose totale di oggi, 0 la toglie
  $root.querySelectorAll("[data-dose]").forEach((b) => b.addEventListener("click", async () => {
    const c = byId(b.dataset.dose);
    if (!c) return;
    const unit = (c.default_unit || "").trim();
    const mine = today.supplements.filter((s) => s.catalog_id === c.id);
    const same = mine.filter((s) => (s.unit || "").trim() === unit);
    const current = same.length ? same.reduce((a, s) => a + s.amount, 0) : (c.default_amount || 0);
    const amount = await doseDialog(c, current);
    if (amount === null || (amount === current && same.length === mine.length)) return;
    try {
      const r = await (await authFetch(`/api/food/catalog/${c.id}/today`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ amount }),
      })).json();
      toast(r.amount ? `✓ ${c.name}: oggi ${qty(r.amount, r.unit)}` : `✓ ${c.name} tolto da oggi`);
      await route(true);
    } catch (e) { alertBox("Errore", e.message); }
  }));
}

async function viewFood(h = "") {
  if (h.startsWith("#/food/saved")) return viewFoodSaved(h);
  if (h.startsWith("#/food/stats")) return viewFoodStats(h);
  const [cfg, daily, list, catalog] = await Promise.all([
    api("/api/config"), api("/api/meals/daily?days=30"), api("/api/meals?limit=300"), api("/api/food/catalog"),
  ]);
  const days = daily.days, today = days[days.length - 1];
  const last7 = days.slice(-7).filter((d) => d.meals);
  const avg7 = last7.length ? last7.reduce((a, d) => a + d.calories, 0) / last7.length : null;

  $view.innerHTML = `
    ${foodHeader("", "Scrivi o detta cosa hai mangiato, anche più pasti insieme: l'AI li divide, deduce tipo, giorno e ora («ieri sera», «alle 13»), cerca gli alimenti e calcola i valori. Tu controlli e salvi. Per i pasti che ripeti spesso usa <a href=\"#/food/saved\">I miei pasti</a>, senza IA.")}
    ${cfg.food_enabled ? "" : `<div class="card notice">Analisi AI non configurata: imposta <code>GEMINI_API_KEY</code> e
      <code>TIDB_HOST</code>/<code>TIDB_USER</code>/<code>TIDB_PASSWORD</code> nel file <code>.env</code> e riavvia il container.</div>`}
    <div class="card">
      <textarea id="meal-text" class="field" rows="3" placeholder="Es. a colazione yogurt greco e una banana, a pranzo 80 g di pasta al pomodoro, a cena salmone e insalata"></textarea>
      <div class="food-controls">
        <button class="btn" id="mic" title="Detta il pasto">🎤</button>
        <input type="file" id="audio-file" accept="audio/*" capture hidden>
        <span class="spacer"></span>
        <button class="btn primary" id="analyze"${cfg.food_enabled ? ' data-enabled="1"' : " disabled"}>Analizza</button>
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
    <div class="card" id="goals-card"><p class="muted">Caricamento…</p></div>
    ${supplementsCardHtml(today, catalog)}
    <div class="card section">
      <h2>Calorie al giorno <span class="muted" style="font-weight:400">(ultimi 30 giorni)</span></h2>
      <div class="chart"><canvas id="kcal"></canvas></div>
    </div>
    <h2 class="section" style="margin-top:22px">Storico</h2>
    ${historyHtml(list.meals)}`;

  if (foodDraft) document.getElementById("meal-text").value = foodDraft.text;
  renderPreview();
  resumeAnalysis();
  setupVoice();
  document.getElementById("analyze").onclick = analyzeMeal;
  document.getElementById("meal-text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) analyzeMeal();
  });

  mealsById = new Map(list.meals.map((m) => [m.id, m]));
  mountGoals(document.getElementById("goals-card")).catch(() => {});
  bindMealButtons($view);

  bindSupplementChips($view, catalog, today);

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

// ---------- assistente ----------
const AGENT_CONV = "agentConv", AGENT_MODEL = "agentModel";
const agent = { busy: false, tokens: 0 };
const ACTION_STATUS = { pending: "in attesa", approved: "fatto", rejected: "rifiutato", failed: "non riuscito", undone: "annullato" };
const AGENT_EXAMPLES = [
  "Quanti km ho corso questo mese rispetto al mese scorso?",
  "Come sta andando il mio passo medio nelle ultime 8 settimane?",
  "Quante proteine ho mangiato in media negli ultimi 7 giorni?",
  "Aggiungi 6 g di creatina a colazione di oggi",
];

// markdown minimo: grassetto, codice, elenchi, a capo (sempre dopo l'escape)
function md(text) {
  const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
  const out = [];
  let list = null;
  for (const raw of String(text).split("\n")) {
    const li = raw.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)/);
    if (li) { (list ||= []).push(`<li>${inline(li[1])}</li>`); continue; }
    if (list) { out.push(`<ul>${list.join("")}</ul>`); list = null; }
    const h = raw.match(/^#{1,4}\s+(.*)/);
    out.push(h ? `<p><b>${inline(h[1])}</b></p>` : raw.trim() ? `<p>${inline(raw)}</p>` : "");
  }
  if (list) out.push(`<ul>${list.join("")}</ul>`);
  return out.join("");
}

function actionCardHtml(a) {
  return `<div class="action-card ${a.status}" data-action="${a.id}" data-conv="${a.conversation_id}">
    <div class="action-head"><b>✏️ ${esc(a.title)}</b><span class="tag">${ACTION_STATUS[a.status] || a.status}</span></div>
    ${a.details.length ? `<ul>${a.details.map((d) => d && typeof d === "object"
      ? `<li><b>${esc(d.label)}:</b><ul>${(d.items || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></li>`   // gruppo (es. Prima / Dopo)
      : `<li>${esc(d)}</li>`).join("")}</ul>` : ""}
    ${a.error && a.status === "failed" ? `<p class="err">${esc(a.error)}</p>` : ""}
    ${a.status === "pending" ? `<div class="actions"><button class="btn" data-reject>Annulla</button><button class="btn primary" data-approve>Conferma</button></div>` : ""}
    ${a.can_undo ? `<div class="actions"><button class="btn small" data-undo>Annulla modifica</button></div>` : ""}
  </div>`;
}

function bindActionCard($card) {
  const id = Number($card.dataset.action), conv = Number($card.dataset.conv);
  const decide = (approve) => agentStream("/api/agent/confirm", { conversation_id: conv, action_id: id, approve }, $card);
  $card.querySelector("[data-approve]")?.addEventListener("click", () => decide(true));
  $card.querySelector("[data-reject]")?.addEventListener("click", () => decide(false));
  $card.querySelector("[data-undo]")?.addEventListener("click", async () => {
    if (!(await modal({ title: "Annullare questa modifica?", html: "Il dato torna com'era prima della conferma.", ok: "Annulla modifica" }))) return;
    try {
      const a = await (await postJson(`/api/agent/actions/${id}/undo`, {})).json();
      replaceCard($card, a);
      loadActionLog();
      refreshView();
    } catch (e) { alertBox("Non riuscito", e.message); }
  });
}
function replaceCard($card, a) {
  const tmp = document.createElement("div");
  tmp.innerHTML = actionCardHtml(a);
  const $new = tmp.firstElementChild;
  $card.replaceWith($new);
  bindActionCard($new);
  return $new;
}

function appendChat(html) {
  const $chat = document.getElementById("chat");
  $chat.querySelector(".chat-empty")?.remove();
  const div = document.createElement("div");
  div.innerHTML = html;
  const el = div.firstElementChild;
  $chat.appendChild(el);
  el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  return el;
}

// un "turno" dell'assistente: passi (richiudibili) + testi + card delle azioni, riempito dallo stream
function newTurn(after) {
  const html = `<div class="msg assistant"><details class="turn-steps" open><summary>Passi</summary><div class="steps running"></div></details><div class="turn-body"></div></div>`;
  if (!after) return appendChat(html);
  const div = document.createElement("div");
  div.innerHTML = html;
  after.after(div.firstElementChild);
  return after.nextElementSibling;
}

async function agentStream(path, body, $afterCard = null) {
  if (agent.busy) return;
  agent.busy = true;
  setAgentBusy(true);
  const $turn = newTurn($afterCard);
  const $steps = $turn.querySelector(".steps"), $body = $turn.querySelector(".turn-body");
  const $details = $turn.querySelector("details");
  let nSteps = 0, tokens = 0;
  const step = (ev) => { nSteps++; addStep($steps, ev); };
  if ($afterCard) $afterCard.querySelectorAll("button").forEach((b) => (b.disabled = true));
  try {
    const r = await postJson(path, body);
    await readNdjson(r, (ev) => {
      if (ev.type === "start") { store.set(AGENT_CONV, ev.conversation_id); }
      else if (ev.type === "step") step(ev);
      else if (ev.type === "usage") tokens += (ev.input || 0) + (ev.output || 0);
      else if (ev.type === "text") $body.insertAdjacentHTML("beforeend", `<div class="bubble">${md(ev.text)}</div>`);
      else if (ev.type === "pending") {
        const tmp = document.createElement("div");
        tmp.innerHTML = actionCardHtml(ev.action);
        $body.appendChild(tmp.firstElementChild);
        bindActionCard($body.lastElementChild);
      } else if (ev.type === "action") {
        const $old = document.querySelector(`[data-action="${ev.action.id}"]`);
        if ($old) replaceCard($old, ev.action);
        loadActionLog();
        if (ev.action.status === "approved") refreshView();         // la pagina sotto mostra subito la modifica
      } else if (ev.type === "error") $body.insertAdjacentHTML("beforeend", `<div class="bubble err">❌ ${esc(ev.detail)}</div>`);
      $turn.scrollIntoView({ block: "end", behavior: "smooth" });
    });
  } catch (e) {
    $body.insertAdjacentHTML("beforeend", `<div class="bubble err">❌ ${esc(e.message)}</div>`);
    if ($afterCard) $afterCard.querySelectorAll("button").forEach((b) => (b.disabled = false));
  } finally {
    $steps.classList.remove("running");
    $details.querySelector("summary").textContent = nSteps ? `${nSteps} passi${tokens ? ` · ${tokens.toLocaleString("it-IT")} token` : ""}` : "Nessun passo";
    if (!nSteps) $details.hidden = true;
    else $details.open = false;
    agent.busy = false;
    setAgentBusy(false);
    loadConversations();
  }
}

function setAgentBusy(b) {
  const $send = document.getElementById("agent-send");
  if ($send) { $send.disabled = b; $send.textContent = b ? "…" : "Invia"; }
}

function renderConversation(conv) {
  const $chat = document.getElementById("chat");
  $chat.innerHTML = "";
  if (!conv || !conv.messages.length) {
    $chat.innerHTML = `<div class="chat-empty">
      <p class="muted">Chiedi qualcosa sui tuoi allenamenti e sui pasti. Le modifiche ai dati chiedono sempre conferma.</p>
      <div class="chips">${AGENT_EXAMPLES.map((q) => `<button class="chip example">${esc(q)}</button>`).join("")}</div></div>`;
    $chat.querySelectorAll(".example").forEach((b) => b.addEventListener("click", () => {
      document.getElementById("agent-text").value = b.textContent;
      sendAgent();
    }));
    return;
  }
  for (const m of conv.messages) {
    if (m.role === "user") { appendChat(`<div class="msg user"><div class="bubble">${esc(m.text)}</div></div>`); continue; }
    const tools = m.tools.length ? `<div class="tools-used">🔧 ${m.tools.map((t) => esc(t.name)).join(", ")}</div>` : "";
    if (m.text || tools) appendChat(`<div class="msg assistant">${tools}${m.text ? `<div class="bubble">${md(m.text)}</div>` : ""}</div>`);
  }
  // azioni ancora da decidere (o appena decise) in fondo alla chat
  for (const a of conv.actions.filter((x) => x.status === "pending")) {
    const $card = appendChat(`<div class="msg assistant">${actionCardHtml(a)}</div>`).firstElementChild;
    bindActionCard($card);
  }
}

async function loadConversations() {
  const $sel = document.getElementById("agent-conv");
  if (!$sel) return;
  try {
    const { conversations } = await (await authFetch("/api/agent/conversations")).json();
    const cur = store.get(AGENT_CONV, "");
    $sel.innerHTML = `<option value="">＋ Nuova chat</option>` + conversations.map((c) =>
      `<option value="${c.id}"${String(c.id) === cur ? " selected" : ""}>${esc(c.title || `Chat ${c.id}`)}</option>`).join("");
  } catch (_) {}
}

async function loadActionLog() {
  const $log = document.getElementById("action-log");
  if (!$log) return;
  try {
    const { actions } = await (await authFetch("/api/agent/actions?limit=30")).json();
    const done = actions.filter((a) => a.status !== "pending");
    $log.innerHTML = done.length ? done.map(actionCardHtml).join("") : `<p class="muted">Nessuna modifica fatta dall'assistente.</p>`;
    $log.querySelectorAll("[data-action]").forEach(bindActionCard);
  } catch (e) { $log.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}

async function openConversation(id) {
  store.set(AGENT_CONV, id || "");
  if (!id) { renderConversation(null); return; }
  try {
    const conv = await (await authFetch(`/api/agent/conversations/${id}`)).json();
    renderConversation(conv);
    const $model = document.getElementById("agent-model");
    if ($model && [...$model.options].some((o) => o.value === conv.model_id)) $model.value = conv.model_id;
  } catch (e) {
    store.set(AGENT_CONV, "");
    renderConversation(null);
  }
}

function sendAgent() {
  const $text = document.getElementById("agent-text");
  const text = $text.value.trim();
  if (!text || agent.busy) return;
  $text.value = "";
  appendChat(`<div class="msg user"><div class="bubble">${esc(text)}</div></div>`);
  const conv = store.get(AGENT_CONV, "");
  agentStream("/api/agent/chat", {
    message: text, conversation_id: conv ? Number(conv) : null,
    model_id: document.getElementById("agent-model").value || null,
  });
}

// ---------- Assistente IA: card volante in basso a destra ----------
// Montata una volta sola fuori dalla vista, così resta aperta (con la sua chat) quando si cambia pagina.
const aiDock = { ready: false };

function mountAiDock() {
  if (document.getElementById("ai-dock")) return;
  const $dock = document.createElement("div");
  $dock.id = "ai-dock";
  $dock.className = "ai-dock";
  $dock.innerHTML = `
    <button class="ai-fab" id="ai-fab" aria-expanded="false" aria-controls="ai-panel">✨ Assistente IA</button>
    <section class="ai-panel card" id="ai-panel" hidden aria-label="Assistente IA">
      <div class="ai-head">
        <b>✨ Assistente IA</b>
        <button class="btn ghost small" id="ai-close" title="Chiudi" aria-label="Chiudi">✕</button>
      </div>
      <div class="agent-bar">
        <select class="field" id="agent-model" title="Modello" aria-label="Modello"></select>
        <select class="field" id="agent-conv" title="Storico delle chat" aria-label="Storico delle chat"><option value="">＋ Nuova chat</option></select>
        <button class="btn small" id="agent-new" title="Nuova chat" aria-label="Nuova chat">＋</button>
        <button class="btn ghost small" id="agent-del" title="Elimina questa chat" aria-label="Elimina questa chat">🗑</button>
      </div>
      <div id="chat" class="chat"></div>
      <form id="agent-form" class="ask">
        <textarea id="agent-text" class="field" rows="2" placeholder="Es. quanti km ho corso a ottobre?"></textarea>
        <button class="btn primary" id="agent-send">Invia</button>
      </form>
      <details id="action-box">
        <summary>Modifiche fatte dall'assistente</summary>
        <div id="action-log" class="action-log"><p class="muted">Caricamento…</p></div>
      </details>
    </section>`;
  document.body.appendChild($dock);
  // durante l'allenamento il pulsante coprirebbe «Termina»: lì non c'è
  const hideOnWorkout = () => document.body.classList.toggle("no-ai", location.hash.startsWith("#/gym/session"));
  window.addEventListener("hashchange", hideOnWorkout);
  hideOnWorkout();
  document.getElementById("ai-fab").addEventListener("click", () => openAiDock());
  document.getElementById("ai-close").addEventListener("click", () => closeAiDock());
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !document.getElementById("ai-panel").hidden) closeAiDock(); });
}

function closeAiDock() {
  document.getElementById("ai-panel").hidden = true;
  const $fab = document.getElementById("ai-fab");
  $fab.hidden = false;
  $fab.setAttribute("aria-expanded", "false");
  $fab.focus();
}

/** Apre la card; con `question` la invia subito (card "Chiedi all'assistente" della Dashboard). */
async function openAiDock(question = "") {
  mountAiDock();
  document.getElementById("ai-panel").hidden = false;
  const $fab = document.getElementById("ai-fab");
  $fab.hidden = true;
  $fab.setAttribute("aria-expanded", "true");
  if (!aiDock.ready) {
    aiDock.ready = true;
    await initAgent();
  }
  const $text = document.getElementById("agent-text");
  $text.focus();
  if (question) { $text.value = question; sendAgent(); }
}

async function initAgent() {
  const $model = document.getElementById("agent-model");
  try {
    const { models, default: def } = await (await authFetch("/api/agent/models")).json();
    $model.innerHTML = models.map((m) => `<option value="${esc(m.id)}"${m.available ? "" : " disabled"}>${esc(m.label)}${m.available ? "" : ` — ${esc(m.problem)}`}${m.allow_write ? "" : " (sola lettura)"}</option>`).join("");
    const saved = store.get(AGENT_MODEL, "");
    $model.value = models.some((m) => m.id === saved && m.available) ? saved : def || "";
    if (!models.some((m) => m.available)) {
      document.getElementById("chat").insertAdjacentHTML("beforebegin", `<div class="notice">Nessun modello disponibile: imposta <code>GEMINI_API_KEY</code> nel file <code>.env</code>.</div>`);
    }
  } catch (e) {
    aiDock.ready = false;                      // riprova alla prossima apertura
    document.getElementById("chat").innerHTML = `<p class="muted">${esc(e.message)}</p>`;
    return;
  }
  $model.addEventListener("change", () => store.set(AGENT_MODEL, $model.value));

  document.getElementById("agent-form").addEventListener("submit", (e) => { e.preventDefault(); sendAgent(); });
  document.getElementById("agent-text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendAgent(); }
  });
  document.getElementById("agent-conv").addEventListener("change", (e) => openConversation(e.target.value));
  document.getElementById("agent-new").addEventListener("click", () => { document.getElementById("agent-conv").value = ""; openConversation(""); });
  document.getElementById("agent-del").addEventListener("click", async () => {
    const id = store.get(AGENT_CONV, "");
    if (!id || !(await confirmBox("Eliminare questa chat? Il registro delle modifiche resta."))) return;
    try { await authFetch(`/api/agent/conversations/${id}`, { method: "DELETE" }); } catch (_) {}
    await openConversation("");
    loadConversations();
  });
  await Promise.all([openConversation(store.get(AGENT_CONV, "")), loadConversations(), loadActionLog()]);
}

// ---------- router ----------
// Ogni sezione si registra con il suo prefisso. I file delle altre sezioni (sleep.js, gym.js…) fanno lo stesso;
// main.js, caricato per ultimo, avvia il router.
const ROUTES = [];
function registerView(prefix, section, view) {
  ROUTES.push({ prefix, section, view });
  ROUTES.sort((a, b) => b.prefix.length - a.prefix.length);
}
let homeRoute = "#/activities";             // dashboard.js la sostituisce con la Dashboard
const LIST_ROUTES = ["#/activities", "#/runs"];
registerView("#/activities", "activities", () => viewActivities());
registerView("#/runs", "runs", () => viewHome());
registerView("#/food", "food", (h) => viewFood(h));
registerView("#/ai", "", () => { location.replace("#/"); openAiDock(); });

// Ridisegna la pagina aperta dopo una modifica dell'assistente (conferma o annulla), senza «Caricamento…» e
// senza tornare in cima. Non lo fa se c'è una modifica a metà (editor di un pasto aperto) o durante l'allenamento.
async function refreshView() {
  if (location.hash.startsWith("#/gym/session") || $view.querySelector("form.meal-edit")) return;
  const y = window.scrollY;
  await route(true);
  window.scrollTo(0, y);
}

async function route(quiet = false) {
  quiet = quiet === true;          // da hashchange arriva un Event
  routeSeq++;
  cleanup();
  let h = location.hash || "#/";
  if (h === "#/" || h === "#" || h.startsWith("#/trend")) h = homeRoute;   // #/trend: vecchia pagina Andamento
  const m = h.match(/^#\/run\/(\d+)/);
  const r = m ? null : ROUTES.find((x) => h === x.prefix || h.startsWith(x.prefix + "/") || h.startsWith(x.prefix + "?"));
  // il dettaglio di un'attività resta sotto la lista da cui lo si è aperto
  const section = m ? (store.get("lastList", "") === "#/runs" ? "runs" : "activities") : r ? r.section : "";
  document.querySelectorAll("[data-nav]").forEach((a) => {
    a.classList.toggle("active", a.dataset.nav === section);
    if (a.dataset.nav === section) a.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
  if (!quiet) $view.innerHTML = `<p class="muted">Caricamento…</p>`;
  try {
    if (m) await viewRun(m[1]);
    else if (r) {
      if (LIST_ROUTES.includes(r.prefix)) store.set("lastList", r.prefix);
      await r.view(h);
    } else $view.innerHTML = `<div class="card empty">Pagina non trovata. <a href="#/">Torna all'inizio</a></div>`;
    if (!quiet) window.scrollTo(0, 0);
  } catch (err) {
    if (err instanceof StaleRoute) return;
    $view.innerHTML = `<div class="card empty">Errore nel caricamento: ${esc(err.message)}</div>`;
  }
}
