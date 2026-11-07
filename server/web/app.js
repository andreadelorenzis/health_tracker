"use strict";

// ---------- utilità ----------
const $view = document.getElementById("view");
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const api = async (path) => {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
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
async function viewHome() {
  const [summary, list] = await Promise.all([
    api("/api/stats/summary?period=week&count=16"),
    api("/api/runs?limit=50"),
  ]);
  if (!list.total) { $view.innerHTML = emptyState(); return; }
  const c = summary.current, all = summary.all_time;

  $view.innerHTML = `
    <h1>Corse</h1>
    <p class="sub">${all.runs} corse · ${km(all.distance_m)} km in totale · passo medio ${pace(all.pace_s_per_km)} /km</p>
    <div class="grid kpis">
      ${kpi("Questa settimana", km(c.week.distance_m), "km", `${c.week.runs} corse`)}
      ${kpi("Questo mese", km(c.month.distance_m), "km", `${c.month.runs} corse`)}
      ${kpi("Quest'anno", km(c.year.distance_m), "km", `${c.year.runs} corse · ${hours(c.year.duration_s)} h`)}
      ${kpi("Ultima corsa", km(list.runs[0].distance_m), "km", dateFmt.format(new Date(list.runs[0].start_time)))}
    </div>
    <div class="card">
      <h2>Km per settimana</h2>
      <div class="chart"><canvas id="weekly"></canvas></div>
    </div>
    <div class="card section">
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
    </div>`;

  $view.querySelectorAll("tr[data-id]").forEach((tr) =>
    tr.addEventListener("click", () => (location.hash = `#/run/${tr.dataset.id}`)));

  chart("weekly", {
    type: "bar",
    data: {
      labels: summary.buckets.map((b) => shortDate.format(new Date(b.period_start))),
      datasets: [{ data: summary.buckets.map((b) => b.distance_m / 1000), backgroundColor: css("--accent"), borderRadius: 6, maxBarThickness: 36 }],
    },
    options: baseChartOptions({
      plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
        title: (i) => `Settimana del ${i[0].label}`,
        label: (i) => { const b = summary.buckets[i.dataIndex]; return `${km(b.distance_m)} km · ${b.runs} corse`; },
      } } },
    }),
  });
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

// ---------- andamento ----------
async function viewTrend() {
  const [monthly, trend, records] = await Promise.all([
    api("/api/stats/summary?period=month&count=24"),
    api("/api/stats/trend"),
    api("/api/stats/records"),
  ]);
  if (!trend.length) { $view.innerHTML = emptyState(); return; }

  // media mobile del passo sulle ultime 5 corse
  const valid = trend.filter((t) => t.pace_s_per_km && t.pace_s_per_km < 900);
  const ma = valid.map((_, i) => {
    const w = valid.slice(Math.max(0, i - 4), i + 1);
    return w.reduce((a, t) => a + t.pace_s_per_km, 0) / w.length;
  });

  $view.innerHTML = `
    <h1>Andamento</h1>
    <p class="sub">Record personali, volume e passo nel tempo</p>
    <h2>Record personali</h2>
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
      <h2>Km al mese</h2>
      <div class="chart"><canvas id="monthly"></canvas></div>
    </div>
    <div class="card section">
      <h2>Passo medio per corsa <span class="muted" style="font-weight:400">(linea: media delle ultime 5)</span></h2>
      <div class="chart tall"><canvas id="pacetrend"></canvas></div>
    </div>`;

  // togli i mesi vuoti iniziali (tenendone almeno 6)
  const firstFull = monthly.buckets.findIndex((b) => b.runs > 0);
  monthly.buckets = monthly.buckets.slice(Math.max(0, Math.min(firstFull, monthly.buckets.length - 6)));

  const accent = css("--accent");
  chart("monthly", {
    type: "bar",
    data: {
      labels: monthly.buckets.map((b) => monthFmt.format(new Date(b.period_start))),
      datasets: [{ data: monthly.buckets.map((b) => b.distance_m / 1000), backgroundColor: accent, borderRadius: 6, maxBarThickness: 32 }],
    },
    options: baseChartOptions({
      plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
        label: (i) => { const b = monthly.buckets[i.dataIndex]; return `${km(b.distance_m)} km · ${b.runs} corse`; },
      } } },
    }),
  });

  chart("pacetrend", {
    type: "line",
    data: {
      labels: valid.map((t) => shortDate.format(new Date(t.date))),
      datasets: [
        { data: valid.map((t) => t.pace_s_per_km), showLine: false, pointRadius: 3, pointBackgroundColor: accent + "77", pointBorderWidth: 0 },
        { data: ma, borderColor: accent, borderWidth: 2, pointRadius: 0, tension: 0.3 },
      ],
    },
    options: baseChartOptions({
      scales: {
        x: { grid: { display: false }, ticks: { color: css("--muted"), maxTicksLimit: 8, maxRotation: 0 } },
        y: { reverse: true, grid: { color: css("--grid") }, ticks: { color: css("--muted"), callback: (v) => pace(v) } },
      },
      onClick: (_e, els) => { if (els.length) location.hash = `#/run/${valid[els[0].index].id}`; },
      plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
        label: (i) => (i.datasetIndex === 0 ? `${pace(i.parsed.y)} /km · ${km(valid[i.dataIndex].distance_m)} km` : `media ${pace(i.parsed.y)} /km`),
      } } },
    }),
  });
}

// ---------- router ----------
async function route() {
  cleanup();
  const h = location.hash || "#/";
  const m = h.match(/^#\/run\/(\d+)/);
  document.querySelectorAll("[data-nav]").forEach((a) =>
    a.classList.toggle("active", (a.dataset.nav === "trend") === h.startsWith("#/trend")));
  $view.innerHTML = `<p class="muted">Caricamento…</p>`;
  try {
    if (m) await viewRun(m[1]);
    else if (h.startsWith("#/trend")) await viewTrend();
    else await viewHome();
    window.scrollTo(0, 0);
  } catch (err) {
    $view.innerHTML = `<div class="card empty">Errore nel caricamento: ${esc(err.message)}</div>`;
  }
}
window.addEventListener("hashchange", route);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", route);
route();
