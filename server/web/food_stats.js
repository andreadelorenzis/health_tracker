"use strict";
// ---------- Pasti → Analisi: andamento, medie vs obiettivo, tipo di pasto, più frequenti, integratori ----------
const MACRO_INFO = { calories: ["Calorie", "kcal"], protein: ["Proteine", "g"], carbs: ["Carboidrati", "g"], fat: ["Grassi", "g"], fiber: ["Fibre", "g"] };
const TYPE_COLORS = { colazione: "--z1", pranzo: "--z2", spuntino: "--z3", cena: "--z4", altro: "--muted" };
const statsState = {
  get period() { return store.get("foodStatsPeriod", "week"); }, set period(v) { store.set("foodStatsPeriod", v); },
  get macro() { return store.get("foodStatsMacro", "calories"); }, set macro(v) { store.set("foodStatsMacro", v); },
  get top() { return store.get("foodStatsTop", "food"); }, set top(v) { store.set("foodStatsTop", v); },
};
const segHtml = (name, options, current) => `<div class="seg" role="group">${options.map(([k, l]) =>
  `<button type="button" data-${name}="${k}" aria-pressed="${k === current}">${l}</button>`).join("")}</div>`;
const fmtMacro = (k, v) => (v == null ? "–" : k === "calories" ? n0(v) : n1(v));

async function viewFoodStats() {
  const period = statsState.period;
  const n = period === "week" ? 12 : 12;
  const [trends, summary, top, supps] = await Promise.all([
    api(`/api/food/stats/trends?period=${period}&n=${n}`), api(`/api/food/stats/summary?period=${period}`),
    api(`/api/food/stats/top?by=${statsState.top}&days=90`), api("/api/food/stats/supplements?days=56"),
  ]);
  $view.innerHTML = `${foodHeader("stats", "Come cambia la tua alimentazione nel tempo. Le medie sono sui giorni registrati: un giorno senza pasti segnati non conta come digiuno.")}
    <div id="score-card"></div>
    <div class="stats-toolbar">${segHtml("period", [["week", "Settimane"], ["month", "Mesi"]], period)}</div>
    ${summaryHtml(summary)}
    <div class="card section">
      <div class="card-head"><h2>Andamento</h2>${segHtml("macro", Object.entries(MACRO_INFO).map(([k, [l]]) => [k, l]), statsState.macro)}</div>
      <p class="muted chart-note">Media giornaliera per ${period === "week" ? "settimana" : "mese"}${trends.targets[statsState.macro] ? ", la linea tratteggiata è l'obiettivo" : ""}.</p>
      <div class="chart"><canvas id="trend-chart"></canvas></div>
    </div>
    <div class="card section">
      <h2>Calorie per tipo di pasto</h2>
      <p class="muted chart-note">Media giornaliera per ${period === "week" ? "settimana" : "mese"}, divisa per colazione, pranzo, spuntino e cena.</p>
      <div class="chart"><canvas id="types-chart"></canvas></div>
    </div>
    <div class="card section">
      <div class="card-head"><h2>Più frequenti <span class="muted" style="font-weight:400">(90 giorni)</span></h2>${segHtml("top", [["food", "Alimenti"], ["meal", "Pasti"]], statsState.top)}</div>
      ${top.rows.length ? `<div class="chart" style="height:${Math.max(160, top.rows.length * 26 + 30)}px"><canvas id="top-chart"></canvas></div>`
        : `<p class="muted">${statsState.top === "meal" ? "Nessun pasto ripetuto almeno due volte." : "Nessun alimento registrato."}</p>`}
    </div>
    ${supplementsCalendarHtml(supps)}
    <div class="card section" id="nutrition-report"></div>`;

  $view.querySelectorAll("[data-period]").forEach((b) => b.onclick = () => { statsState.period = b.dataset.period; route(true); });
  $view.querySelectorAll("[data-macro]").forEach((b) => b.onclick = () => { statsState.macro = b.dataset.macro; route(true); });
  $view.querySelectorAll("[data-top]").forEach((b) => b.onclick = () => { statsState.top = b.dataset.top; route(true); });
  trendChart(trends);
  typesChart(trends);
  if (top.rows.length) topChart(top);
  if (typeof mountScoreCard === "function") mountScoreCard(document.getElementById("score-card")).catch(() => {});
  if (typeof mountNutritionReport === "function") mountNutritionReport(document.getElementById("nutrition-report"));
  else document.getElementById("nutrition-report").remove();
}

function summaryHtml(s) {
  const span = s.span_days === 7 ? "7 giorni" : "30 giorni";
  const delta = (r) => {
    if (r.delta_pct == null) return '<span class="muted">–</span>';
    const sign = r.delta_pct > 0 ? "+" : "";
    return `<span class="${Math.abs(r.delta_pct) < 5 ? "muted" : ""}">${sign}${r.delta_pct}%</span>`;
  };
  const goal = (r) => {
    if (r.target_pct == null) return '<span class="muted">–</span>';
    const ok = r.key === "calories" ? Math.abs(r.target_pct - 100) <= 10 : r.target_pct >= 90;
    return `<span style="color:var(${ok ? "--z2" : "--z3"})">${r.target_pct}%</span>`;
  };
  return `<div class="card section">
    <h2>Ultimi ${span} <span class="muted" style="font-weight:400">(${s.logged_days} giorni registrati)</span></h2>
    ${s.logged_days ? `<div class="table-wrap" style="margin:0"><table class="items stats-summary">
      <thead><tr><th></th><th>Media al giorno</th><th>Obiettivo</th><th>% obiettivo</th><th>vs ${span} prima</th></tr></thead>
      <tbody>${s.rows.map((r) => `<tr><td>${MACRO_INFO[r.key][0]}</td>
        <td><b>${fmtMacro(r.key, r.avg)}</b> ${MACRO_INFO[r.key][1]}</td>
        <td>${r.target ? `${fmtMacro(r.key, r.target)} ${MACRO_INFO[r.key][1]}` : '<span class="muted">–</span>'}</td>
        <td>${goal(r)}</td>
        <td>${delta(r)}${r.previous != null ? ` <span class="muted">(${fmtMacro(r.key, r.previous)})</span>` : ""}</td></tr>`).join("")}</tbody>
    </table></div>` : `<p class="muted">Nessun pasto registrato negli ultimi ${span}.</p>`}
  </div>`;
}

function trendChart(t) {
  const k = statsState.macro, target = t.targets[k], ps = t.periods;
  const datasets = [{ data: ps.map((p) => p[k]), borderColor: css("--accent"), backgroundColor: css("--accent"), tension: 0.3, pointRadius: 3, spanGaps: true }];
  if (target) datasets.push({ data: ps.map(() => target), borderColor: css("--muted"), borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0 });
  chart("trend-chart", {
    type: "line", data: { labels: ps.map((p) => p.label), datasets },
    options: baseChartOptions({ plugins: { legend: { display: false }, tooltip: { displayColors: false, filter: (i) => i.datasetIndex === 0, callbacks: {
      label: (i) => { const p = ps[i.dataIndex]; return `${fmtMacro(k, p[k])} ${MACRO_INFO[k][1]} al giorno · ${p.logged_days}/${p.days} giorni registrati`; },
    } } } }),
  });
}

function typesChart(t) {
  const ps = t.periods, types = Object.keys(TYPE_COLORS).filter((ty) => ps.some((p) => p.by_type[ty]));
  chart("types-chart", {
    type: "bar",
    data: { labels: ps.map((p) => p.label), datasets: types.map((ty) => ({
      label: ty, data: ps.map((p) => p.by_type[ty]), backgroundColor: css(TYPE_COLORS[ty]), borderRadius: 4, maxBarThickness: 34, stack: "k" })) },
    options: (() => {
      const o = baseChartOptions({ plugins: { legend: { display: true, position: "bottom", labels: { color: css("--muted"), boxWidth: 12 } },
        tooltip: { callbacks: { label: (i) => `${i.dataset.label}: ${n0(i.raw)} kcal` } } } });
      o.scales.x.stacked = true; o.scales.y.stacked = true;
      return o;
    })(),
  });
}

function topChart(top) {
  const rows = top.rows;
  const o = baseChartOptions({ indexAxis: "y", plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
    label: (i) => { const r = rows[i.dataIndex]; return top.by === "food" ? `${r.count} volte · ${n0(r.grams)} g · ${n0(r.kcal)} kcal in totale` : `${r.count} volte · ${n0(r.kcal)} kcal in media${r.saved ? " · pasto salvato" : ""}`; },
  } } } });
  o.scales = { x: { grid: { color: css("--grid") }, ticks: { color: css("--muted"), precision: 0 }, border: { display: false } },
               y: { grid: { display: false }, ticks: { color: css("--text"), autoSkip: false, callback(v) { const l = this.getLabelForValue(v); return l.length > 34 ? `${l.slice(0, 33)}…` : l; } } } };
  chart("top-chart", { type: "bar", data: { labels: rows.map((r) => r.name), datasets: [{ data: rows.map((r) => r.count), backgroundColor: css("--accent"), borderRadius: 4, maxBarThickness: 18 }] }, options: o });
}

function supplementsCalendarHtml(s) {
  if (!s.rows.length) return `<div class="card section"><h2>Integratori</h2><p class="muted">Nessun integratore registrato nelle ultime ${s.days / 7} settimane.</p></div>`;
  const end = new Date(`${s.to}T12:00`);
  const days = Array.from({ length: s.days }, (_, i) => { const d = new Date(end); d.setDate(d.getDate() - (s.days - 1 - i)); return localInputValue(d).slice(0, 10); });
  return `<div class="card section">
    <h2>Integratori <span class="muted" style="font-weight:400">(ultime ${s.days / 7} settimane)</span></h2>
    <p class="muted chart-note">Ogni quadratino è un giorno, oggi è a destra. La costanza conta i giorni dal primo in cui compare nel periodo.</p>
    <div class="supp-cal">${s.rows.map((r) => {
      const set = new Set(r.days);
      return `<div class="supp-row"><div class="supp-name"><b>${esc(r.name)}</b>
          <span class="muted">${r.adherence_pct}% · ${r.taken} giorni · ${qty(r.avg_amount, r.unit)}</span></div>
        <div class="supp-cells" style="grid-template-columns:repeat(${s.days},1fr)">${days.map((d) =>
          `<i class="${set.has(d) ? "on" : d < r.since ? "pre" : ""}" title="${d}${set.has(d) ? ": preso" : ""}"></i>`).join("")}</div></div>`;
    }).join("")}</div>
  </div>`;
}

// ---------- punteggio dell'alimentazione ----------
const GOAL_LABEL = { cut: "dimagrire", maintain: "mantenere", bulk: "mettere su massa" };
const scoreColor = (v) => (v == null ? "--muted" : v >= 75 ? "--z2" : v >= 50 ? "--z3" : "--z5");

function componentRows(comps) {
  return comps.map((c) => `<div class="score-comp">
    <span>${esc(c.label)}</span>
    <div class="goal-track"><i style="width:${(c.score / c.max) * 100}%;background:var(${scoreColor((c.score / c.max) * 100)})"></i></div>
    <b>${n1(c.score)}<small>/${c.max}</small></b>
    <small class="muted">${c.key === "macro" ? esc(c.target) : `${n1(c.value)} ${esc(c.unit)} · obiettivo ${esc(c.target)}`}</small>
  </div>`).join("");
}

async function mountScoreCard($el) {
  const d = await api("/api/food/score?weeks=12");
  const scored = d.weeks.filter((w) => w.total != null);
  if (!scored.length) {
    $el.innerHTML = `<div class="card section"><h2>Punteggio dell'alimentazione</h2>
      <p class="muted">Serve almeno una settimana con ${d.min_days} giorni registrati.</p></div>`;
    return;
  }
  let sel = scored[scored.length - 1].week_start;
  const render = () => {
    const w = d.weeks.find((x) => x.week_start === sel);
    $el.innerHTML = `<div class="card section score-card">
      <div class="card-head"><h2>Punteggio dell'alimentazione</h2>
        <select class="field" data-week aria-label="Settimana">${scored.map((x) => `<option value="${x.week_start}"${x.week_start === sel ? " selected" : ""}>settimana del ${esc(x.label)}${x.current ? " (in corso)" : ""}</option>`).join("")}</select></div>
      <div class="score-top">
        <div class="score-big" style="color:var(${scoreColor(w.total)})">${w.total}<small>/100</small></div>
        <div class="score-subs">
          <div><span class="muted">Alimentazione sana</span><b style="color:var(${scoreColor(w.health.score)})">${w.health.score}</b></div>
          <div><span class="muted">Obiettivo: ${GOAL_LABEL[d.goal] || d.goal}</span><b style="color:var(${scoreColor(w.goal.score)})">${w.goal.score ?? "–"}</b></div>
          <div class="muted" style="font-size:.8rem">${w.logged_days} giorni registrati · voto = metà sano + metà obiettivo</div>
        </div>
        <div class="chart score-trend"><canvas id="score-trend"></canvas></div>
      </div>
      <details class="score-details"><summary>Dettaglio dei punti</summary>
        <h3>Alimentazione sana <span class="muted">(10 componenti, quantità per 1000 kcal)</span></h3>
        ${componentRows(w.health.components)}
        <h3>Obiettivo <span class="muted">(${GOAL_LABEL[d.goal] || d.goal})</span></h3>
        ${w.goal.components.length ? componentRows(w.goal.components) : ""}
        ${w.goal.note ? `<p class="muted draft-note">${esc(w.goal.note)}</p>` : ""}
        <p class="muted draft-note">Criteri dall'Healthy Eating Index 2020, dall'AHEI-2010 e dal DQI-I; proteine e andamento del peso secondo le
          raccomandazioni per lo sport (ISSN, Helms 2014, Morton 2018, Iraki 2019). Contano solo grammi per gruppo alimentare e
          valori nutrizionali, non come è scritto il pasto. Tipo di obiettivo e calorie si impostano in Obiettivi, nel Registro.</p>
      </details>
    </div>`;
    $el.querySelector("[data-week]").onchange = (e) => { sel = e.target.value; render(); };
    chart("score-trend", {
      type: "line",
      data: { labels: d.weeks.map((x) => x.label), datasets: [
        { data: d.weeks.map((x) => x.total), borderColor: css("--accent"), backgroundColor: css("--accent"), tension: 0.3, pointRadius: 2.5, spanGaps: true },
      ] },
      options: (() => {
        const o = baseChartOptions({ plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
          label: (i) => { const x = d.weeks[i.dataIndex]; return x.total == null ? "pochi giorni registrati" : `${x.total}/100 · sano ${x.health.score} · obiettivo ${x.goal.score ?? "–"}`; } } } } });
        o.scales.y.min = 0; o.scales.y.max = 100; o.scales.x.ticks.maxTicksLimit = 6;
        return o;
      })(),
    });
  };
  render();
}
