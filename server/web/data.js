"use strict";
// ---------- altri dati: metriche di salute e dataset grezzi ----------
const DATA_RANGES = [["7", "7 g"], ["30", "30 g"], ["90", "90 g"], ["365", "1 anno"], ["all", "Tutto"]];
const metricValue = (v, m) => (v == null ? "–" : Number(v).toLocaleString("it-IT", { maximumFractionDigits: m.decimals ?? 1, minimumFractionDigits: 0 }));
const dataDay = (t) => (t ? shortDate.format(new Date(`${t.slice(0, 10)}T12:00`)) : "–");

async function viewDataOverview() {
  const [{ metrics }, { datasets }] = await Promise.all([api("/api/metrics"), api("/api/raw")]);
  const rawRows = datasets.reduce((a, d) => a + d.count, 0);
  if (!metrics.length && !datasets.length) {
    $view.innerHTML = `<h1>Altri dati</h1><div class="card empty">Ancora nessun dato. Reimporta l'export di Samsung Health:
      ora vengono importati anche frequenza cardiaca, HRV, passi, peso e tutti gli altri dataset.</div>`;
    return;
  }
  const groups = new Map();
  for (const m of metrics) (groups.get(m.category) || groups.set(m.category, []).get(m.category)).push(m);
  $view.innerHTML = `
    <h1>Altri dati</h1>
    <p class="sub">Tutto quello che arriva da Samsung Health oltre ad allenamenti e sonno. Tocca una metrica per il grafico.</p>
    ${[...groups].map(([cat, list]) => `
      <h2 class="section">${esc(cat)}</h2>
      <div class="grid kpis">${list.map((m) => `
        <a class="card kpi" href="#/data/${encodeURIComponent(m.metric)}">
          <div class="label">${esc(m.label)}</div>
          <div class="value">${metricValue(m.last_value, m)}${m.unit ? `<small>${esc(m.unit)}</small>` : ""}</div>
          <div class="hint">${dataDay(m.last)} · ${m.count.toLocaleString("it-IT")} valori</div>
        </a>`).join("")}</div>`).join("")}
    <h2 class="section">Dati grezzi</h2>
    <a class="card raw-link" href="#/data/raw">
      <b>${datasets.length} dataset di Samsung Health</b>
      <span class="muted">${rawRows.toLocaleString("it-IT")} righe conservate così come sono, con tutte le colonne →</span>
    </a>
    <div class="card section" id="backups"><p class="muted">Caricamento…</p></div>`;
  mountBackups(document.getElementById("backups"));
}

async function viewMetric(metric) {
  const range = store.get("dataRange", "30");
  const today = keyOf(new Date());
  const start = range === "all" ? "2000-01-01" : addDays(today, -(Number(range) - 1));
  const hourly = store.get("dataHourly", "") === "1";
  const first = await api(`/api/metrics/${encodeURIComponent(metric)}?start=${start}&end=${today}`);
  const canHour = !first.daily && Number(range) <= 7;
  const d = canHour && hourly ? await api(`/api/metrics/${encodeURIComponent(metric)}?start=${start}&end=${today}&aggregate=hour`) : first;
  const pts = d.points, st = d.stats;
  const isSum = d.fn === "sum";
  const label = (p) => (p.t.length > 10 ? `${dataDay(p.t)} ${p.t.slice(11, 16)}` : dataDay(p.t));

  $view.innerHTML = `
    <a class="back" href="#/data">← Altri dati</a>
    <h1>${esc(d.label)}</h1>
    <p class="sub">${esc(d.category)}${d.unit ? ` · ${esc(d.unit)}` : ""} · ${d.aggregate === "day" ? (isSum ? "totale per giorno" : d.fn === "last" ? "valore del giorno" : "media per giorno") : d.aggregate === "hour" ? "media per ora" : "valori originali"}</p>
    <div class="data-tools">
      <div class="seg" role="group" aria-label="Periodo">${DATA_RANGES.map(([k, l]) => `<button data-range="${k}" aria-pressed="${k === range}">${l}</button>`).join("")}</div>
      ${canHour ? `<label class="check"><input type="checkbox" id="data-hourly" ${hourly ? "checked" : ""}> per ora</label>` : ""}
    </div>
    ${pts.length ? `
    <div class="grid kpis section">
      ${kpi("Ultimo", metricValue(st.last, d), d.unit, label(pts[pts.length - 1]))}
      ${kpi(isSum ? "Media al giorno" : "Media", metricValue(st.avg, d), d.unit)}
      ${kpi("Minimo", metricValue(st.min, d), d.unit)}
      ${kpi("Massimo", metricValue(st.max, d), d.unit)}
    </div>
    <div class="card section"><div class="chart"><canvas id="metric-chart"></canvas></div></div>
    <div class="card section">
      <h2>Valori <span class="muted" style="font-weight:400">(${pts.length > 120 ? "ultimi 120 di " : ""}${pts.length})</span></h2>
      <div class="table-wrap"><table class="runs">
        <thead><tr><th>Quando</th><th class="num">${isSum ? "Totale" : "Valore"}</th>${pts[0].n != null && !d.daily ? '<th class="num">Min</th><th class="num">Max</th><th class="num hide-sm">Misure</th>' : ""}</tr></thead>
        <tbody>${pts.slice(-120).reverse().map((p) => `<tr><td>${label(p)}</td><td class="num">${metricValue(p.v, d)}</td>
          ${p.n != null && !d.daily ? `<td class="num">${metricValue(p.min, d)}</td><td class="num">${metricValue(p.max, d)}</td><td class="num hide-sm">${p.n}</td>` : ""}</tr>`).join("")}</tbody>
      </table></div>
    </div>` : `<div class="card empty section">Nessun valore in questo periodo. Prova un intervallo più lungo.</div>`}`;

  $view.querySelectorAll("[data-range]").forEach((b) => b.addEventListener("click", () => { store.set("dataRange", b.dataset.range); route(); }));
  document.getElementById("data-hourly")?.addEventListener("change", (e) => { store.set("dataHourly", e.target.checked ? "1" : ""); route(); });
  if (!pts.length) return;

  const accent = css("--accent");
  const band = !isSum && pts[0].n != null && !d.daily && pts.some((p) => p.max !== p.min);
  chart("metric-chart", {
    type: isSum ? "bar" : "line",
    data: {
      labels: pts.map(label),
      datasets: [
        { label: d.label, data: pts.map((p) => p.v), borderColor: accent, backgroundColor: isSum ? accent : "transparent",
          borderWidth: 2, pointRadius: pts.length > 60 ? 0 : 2.5, tension: 0.25, borderRadius: 5, maxBarThickness: 28, spanGaps: true },
        ...(band ? [
          { label: "Massimo", data: pts.map((p) => p.max), borderColor: "transparent", pointRadius: 0, fill: "+1", backgroundColor: accent + "22", tension: 0.25 },
          { label: "Minimo", data: pts.map((p) => p.min), borderColor: "transparent", pointRadius: 0, tension: 0.25 },
        ] : []),
      ],
    },
    options: baseChartOptions({
      plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
        label: (i) => `${i.dataset.label}: ${metricValue(i.raw, d)} ${d.unit}`,
      } } },
      scales: {
        x: { grid: { display: false }, ticks: { color: css("--muted"), maxRotation: 0, autoSkipPadding: 14 } },
        y: { beginAtZero: isSum, grid: { color: css("--grid") }, ticks: { color: css("--muted") }, border: { display: false } },
      },
    }),
  });
}

async function viewRawList() {
  const { datasets } = await api("/api/raw");
  $view.innerHTML = `
    <a class="back" href="#/data">← Altri dati</a>
    <h1>Dati grezzi</h1>
    <p class="sub">Le righe dei file di Samsung Health, conservate con tutte le colonne originali. Servono per analisi future
      e all'assistente, che le può interrogare.</p>
    <div class="card"><div class="table-wrap"><table class="runs">
      <thead><tr><th>Dataset</th><th class="num">Righe</th><th class="hide-sm">Dal</th><th class="hide-sm">Al</th></tr></thead>
      <tbody>${datasets.map((d) => `<tr data-ds="${esc(d.dataset)}">
        <td>${esc(d.dataset.replace(/^com\.samsung\.s?health\./, ""))}</td><td class="num">${d.count.toLocaleString("it-IT")}</td>
        <td class="hide-sm">${dataDay(d.first)}</td><td class="hide-sm">${dataDay(d.last)}</td></tr>`).join("")}</tbody>
    </table></div></div>`;
  $view.querySelectorAll("tr[data-ds]").forEach((tr) => tr.addEventListener("click", () => (location.hash = `#/data/raw/${encodeURIComponent(tr.dataset.ds)}`)));
}

async function viewRawDataset(dataset, page = 0) {
  const SIZE = 50;
  const d = await api(`/api/raw/${encodeURIComponent(dataset)}?limit=${SIZE}&offset=${page * SIZE}`);
  // le colonne più piene per prime; quelle tecniche in fondo
  const counts = new Map();
  for (const r of d.rows) for (const k of Object.keys(r)) if (r[k] != null) counts.set(k, (counts.get(k) || 0) + 1);
  const tech = /^(create_sh_ver|modify_sh_ver|deviceuuid|pkg_name|datauuid|update_time|create_time|time_offset|client_data)/;
  const cols = [...counts.keys()].sort((a, b) => tech.test(a) - tech.test(b) || (a === "start_time" ? -1 : b === "start_time" ? 1 : 0));
  const pages = Math.ceil(d.total / SIZE);
  $view.innerHTML = `
    <a class="back" href="#/data/raw">← Dati grezzi</a>
    <h1>${esc(dataset.replace(/^com\.samsung\.s?health\./, ""))}</h1>
    <p class="sub">${d.total.toLocaleString("it-IT")} righe · ${cols.length} colonne · le più recenti prima</p>
    <div class="card"><div class="table-wrap raw-table"><table class="runs">
      <thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${d.rows.map((r) => `<tr>${cols.map((c) => `<td title="${esc(r[c] ?? "")}">${esc(String(r[c] ?? "").slice(0, 40))}</td>`).join("")}</tr>`).join("")}</tbody>
    </table></div>
    ${pages > 1 ? `<div class="pager">
      <button class="btn small" id="raw-prev" ${page === 0 ? "disabled" : ""}>‹ Più recenti</button>
      <span class="muted">pagina ${page + 1}/${pages}</span>
      <button class="btn small" id="raw-next" ${page >= pages - 1 ? "disabled" : ""}>Meno recenti ›</button></div>` : ""}</div>`;
  const go = (p) => viewRawDataset(dataset, p).catch((e) => { if (!(e instanceof StaleRoute)) alertBox("Errore", e.message); });
  document.getElementById("raw-prev")?.addEventListener("click", () => go(page - 1));
  document.getElementById("raw-next")?.addEventListener("click", () => go(page + 1));
}

function viewData(hash) {
  const parts = hash.split("?")[0].split("/").slice(2).map(decodeURIComponent);
  if (parts[0] === "raw") return parts[1] ? viewRawDataset(parts[1]) : viewRawList();
  return parts[0] ? viewMetric(parts[0]) : viewDataOverview();
}
registerView("#/data", "data", viewData);
