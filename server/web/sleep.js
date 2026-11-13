"use strict";
// ---------- sonno ----------
const SLEEP_STAGES = {
  awake: { label: "Sveglio", color: "--z4" },
  rem: { label: "REM", color: "--z2" },
  light: { label: "Leggero", color: "--z1" },
  deep: { label: "Profondo", color: "--deep" },
};
const STAGE_KEYS = Object.keys(SLEEP_STAGES);
const sleepDur = (min) => (min == null ? "–" : hm(min * 60));
const clock = (isoLocal) => isoLocal.slice(11, 16);
const nightLabel = (s) => F.full.format(kDate(s.night));

function hypnogramHtml(d) {
  const total = d.in_bed_min || 1;
  if (!d.stages.length) {
    return `<p class="muted">Per questo sonno non ci sono le fasi: solo inizio, fine e durata.</p>`;
  }
  const segs = d.stages.map((s) => {
    const row = STAGE_KEYS.indexOf(s.stage);
    return `<i style="left:${(s.start_min / total) * 100}%;width:${Math.max(0.15, ((s.end_min - s.start_min) / total) * 100)}%;top:${row * 25}%;background:var(${SLEEP_STAGES[s.stage].color})" title="${SLEEP_STAGES[s.stage].label} · ${Math.round(s.end_min - s.start_min)} min"></i>`;
  }).join("");
  return `
    <div class="hypno">
      <div class="hypno-rows">${STAGE_KEYS.map((k) => `<span>${SLEEP_STAGES[k].label}</span>`).join("")}</div>
      <div class="hypno-plot">${segs}</div>
    </div>
    <div class="hypno-axis"><span>${clock(d.local_start)}</span><span>${clock(d.local_end)}</span></div>
    <div class="chips stage-legend">${STAGE_KEYS.map((k) => `<span class="chip" style="background:color-mix(in srgb, var(${SLEEP_STAGES[k].color}) 18%, transparent);color:var(--text)">
      <i style="background:var(${SLEEP_STAGES[k].color})"></i>${SLEEP_STAGES[k].label} ${sleepDur(d[`${k}_min`])}</span>`).join("")}</div>`;
}

async function showSleepDetail(id) {
  const $box = document.getElementById("sleep-detail");
  if (!$box) return;
  try {
    const d = await api(`/api/sleep/${id}`);
    $box.innerHTML = `
      <div class="card-head">
        <h2>${d.is_nap ? "Pisolino" : "Notte"} di ${nightLabel(d)}</h2>
        <span class="muted">${clock(d.local_start)} → ${clock(d.local_end)} · ${sleepDur(d.duration_min)} dormiti${d.score ? ` · punteggio ${n0(d.score)}` : ""}${d.efficiency ? ` · efficienza ${n0(d.efficiency)}%` : ""}</span>
      </div>
      ${hypnogramHtml(d)}`;
    document.querySelectorAll("tr[data-sleep]").forEach((tr) => tr.classList.toggle("selected", tr.dataset.sleep === String(id)));
  } catch (e) {
    if (!(e instanceof StaleRoute)) $box.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
  }
}

async function viewSleep() {
  const [sum, list] = await Promise.all([api("/api/sleep/summary?days=30"), api("/api/sleep?limit=120")]);
  if (!list.sleep.length) {
    $view.innerHTML = `<h1>Sonno</h1><div class="card empty">Nessun dato sul sonno. Reimporta l'export di Samsung Health
      (ora importa anche sonno e metriche) oppure sincronizza l'app HealthSync aggiornata.</div>`;
    return;
  }
  const last = list.sleep.find((s) => !s.is_nap) || list.sleep[0];
  const a7 = sum.avg_7, a30 = sum.avg_30;
  const nights = sum.nights;
  const spread = (a) => (a.bedtime_spread_min == null ? "" : `orari ±${n0(a.bedtime_spread_min)} min`);

  $view.innerHTML = `
    <h1>Sonno</h1>
    <p class="sub">Ultimo sonno registrato: ${nightLabel(last)}</p>
    <div class="grid kpis">
      ${kpi("Ultima notte", sleepDur(last.duration_min), "", `${clock(last.local_start)} → ${clock(last.local_end)}`)}
      ${kpi("Punteggio", last.score ? n0(last.score) : "–", "", last.efficiency ? `efficienza ${n0(last.efficiency)}%` : "")}
      ${kpi("Profondo + REM", sleepDur(last.deep_min + last.rem_min), "", `${sleepDur(last.deep_min)} profondo · ${sleepDur(last.rem_min)} REM`)}
      ${kpi("Media 7 notti", a7.nights ? sleepDur(a7.duration_min) : "–", "", a7.nights ? `${a7.nights} notti · a letto ${a7.bedtime}` : "nessuna notte registrata")}
      ${kpi("Media 30 notti", a30.nights ? sleepDur(a30.duration_min) : "–", "", a30.nights ? `${a30.nights} notti · ${spread(a30)}` : "nessuna notte registrata")}
    </div>
    <div class="card section" id="sleep-detail"><p class="muted">Caricamento…</p></div>
    <div class="card section">
      <h2>Ultime 30 notti <span class="muted" style="font-weight:400">(ore per fase, per giorno di risveglio)</span></h2>
      <div class="chart"><canvas id="sleep-chart"></canvas></div>
    </div>
    <div class="card section">
      <h2>Tutti i sonni</h2>
      <div class="table-wrap"><table class="runs">
        <thead><tr><th>Risveglio</th><th>Orari</th><th class="num">Dormito</th><th class="num hide-sm">Profondo</th>
          <th class="num hide-sm">REM</th><th class="num">Punteggio</th></tr></thead>
        <tbody>${list.sleep.map((s) => `
          <tr data-sleep="${s.id}">
            <td>${dateFmt.format(new Date(`${s.night}T12:00`))}${s.is_nap ? ' <span class="tag">pisolino</span>' : ""}</td>
            <td>${clock(s.local_start)} → ${clock(s.local_end)}</td>
            <td class="num">${sleepDur(s.duration_min)}</td>
            <td class="num hide-sm">${s.deep_min ? sleepDur(s.deep_min) : "–"}</td>
            <td class="num hide-sm">${s.rem_min ? sleepDur(s.rem_min) : "–"}</td>
            <td class="num">${s.score ? n0(s.score) : "–"}</td>
          </tr>`).join("")}</tbody>
      </table></div>
    </div>`;

  $view.querySelectorAll("tr[data-sleep]").forEach((tr) => tr.addEventListener("click", () => {
    showSleepDetail(tr.dataset.sleep);
    document.getElementById("sleep-detail").scrollIntoView({ block: "nearest", behavior: "smooth" });
  }));
  showSleepDetail(last.id);

  const order = ["deep", "light", "rem", "awake"];
  chart("sleep-chart", {
    type: "bar",
    data: {
      labels: nights.map((n) => shortDate.format(new Date(`${n.date}T12:00`))),
      datasets: order.map((k) => ({
        label: SLEEP_STAGES[k].label, data: nights.map((n) => (n[`${k}_min`] || 0) / 60),
        backgroundColor: css(SLEEP_STAGES[k].color), stack: "s", maxBarThickness: 26,
      })),
    },
    options: baseChartOptions({
      plugins: {
        legend: { display: true, position: "bottom", labels: { color: css("--muted"), boxWidth: 12 } },
        tooltip: { callbacks: {
          label: (i) => `${i.dataset.label}: ${sleepDur(i.raw * 60)}`,
          footer: (items) => { const n = nights[items[0].dataIndex]; return n.duration_min ? `Dormito ${sleepDur(n.duration_min)} · ${n.bedtime} → ${n.wake_time}` : "Nessun dato"; },
        } },
      },
      scales: {
        x: { stacked: true, grid: { display: false }, ticks: { color: css("--muted"), maxRotation: 0, autoSkipPadding: 12 } },
        y: { stacked: true, grid: { color: css("--grid") }, ticks: { color: css("--muted"), callback: (v) => `${v} h` }, border: { display: false } },
      },
    }),
  });
}
registerView("#/sleep", "sleep", viewSleep);
