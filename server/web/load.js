"use strict";
// ---------- carico e recupero, obiettivi nutrizionali, backup ----------
const ZONE_LABEL = { basso: "Carico basso", ottimale: "Carico ottimale", attenzione: "Attenzione", rischio: "Rischio sovraccarico" };
const ZONE_COLOR = { basso: "--z1", ottimale: "--z2", attenzione: "--z3", rischio: "--z5" };
const readinessColor = (r) => (r == null ? "--muted" : r >= 70 ? "--z2" : r >= 45 ? "--z3" : "--z5");

async function viewLoad() {
  const d = await api("/api/load?days=60");
  const t = d.today, r = d.last_readiness;
  const s = d.series;
  $view.innerHTML = `
    <a class="back" href="#/">← Dashboard</a>
    <h1>Carico e recupero</h1>
    <p class="sub">Carico = minuti × intensità di ogni allenamento. Prontezza = HRV e FC nel sonno rispetto alla tua media, più il sonno della notte. Stime, non dati medici.</p>
    ${d.alerts.map((a) => `<div class="card notice">⚠️ ${esc(a)}</div>`).join("")}
    <div class="grid kpis">
      ${kpi("Prontezza", r ? `<span style="color:var(${readinessColor(r.readiness)})">${r.readiness}</span>` : "–", "/100",
        r ? `${shortDate.format(new Date(r.date))}${r.hrv ? ` · HRV ${n0(r.hrv)} ms` : ""}${r.resting_hr ? ` · FC ${n0(r.resting_hr)}` : ""}` : "servono HRV, FC nel sonno o sonno")}
      ${kpi("Rapporto acuto/cronico", t.ratio ?? "–", "", t.zone ? `<span style="color:var(${ZONE_COLOR[t.zone]})">${ZONE_LABEL[t.zone]}</span>` : "servono almeno 4 settimane di dati")}
      ${kpi("Carico 7 giorni", n0(t.acute), "", `media 4 settimane ${n0(t.chronic)}`)}
    </div>
    <div class="card section"><h2>Carico giornaliero e rapporto acuto/cronico</h2>
      <p class="muted" style="margin-top:0">Fascia verde 0,8-1,3: carico in linea con le ultime settimane. Sopra 1,5 il rischio di sovraccarico cresce.</p>
      <div class="chart"><canvas id="load-chart"></canvas></div></div>
    <div class="card section"><h2>Prontezza</h2><div class="chart"><canvas id="ready-chart"></canvas></div></div>`;

  const labels = s.map((x) => shortDate.format(new Date(x.date)));
  const band = {
    id: "acwrBand",
    beforeDraw(c) {
      const y = c.scales.y1; if (!y) return;
      const { ctx, chartArea: a } = c;
      const top = y.getPixelForValue(1.3), bot = y.getPixelForValue(0.8);
      ctx.save(); ctx.fillStyle = css("--z2") + "1f"; ctx.fillRect(a.left, top, a.right - a.left, bot - top); ctx.restore();
    },
  };
  chart("load-chart", {
    type: "bar",
    data: { labels, datasets: [
      { label: "Carico", data: s.map((x) => x.load), backgroundColor: css("--accent") + "99", borderRadius: 4, yAxisID: "y", order: 2 },
      { label: "Rapporto", type: "line", data: s.map((x) => x.ratio), borderColor: css("--text"), borderWidth: 2, pointRadius: 0, yAxisID: "y1", spanGaps: true, order: 1 },
    ] },
    options: baseChartOptions({
      plugins: { legend: { display: true, position: "bottom", labels: { color: css("--muted"), boxWidth: 12 } } },
      scales: {
        x: { grid: { display: false }, ticks: { color: css("--muted"), maxRotation: 0, autoSkipPadding: 14 } },
        y: { grid: { color: css("--grid") }, ticks: { color: css("--muted") }, border: { display: false } },
        y1: { position: "right", min: 0, suggestedMax: 2, grid: { display: false }, ticks: { color: css("--muted") } },
      },
    }),
    plugins: [band],
  });
  chart("ready-chart", {
    type: "line",
    data: { labels, datasets: [{ data: s.map((x) => x.readiness), borderColor: css("--z2"), backgroundColor: css("--z2") + "22",
      fill: true, tension: 0.3, pointRadius: 2, spanGaps: true }] },
    options: baseChartOptions({ plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
      label: (i) => { const x = s[i.dataIndex]; return [`Prontezza ${x.readiness}`, x.hrv ? `HRV ${n0(x.hrv)} ms` : "", x.resting_hr ? `FC a riposo ${n0(x.resting_hr)}` : "", x.sleep_min ? `Sonno ${hm(x.sleep_min * 60)}` : ""].filter(Boolean); } } } },
      scales: { x: { grid: { display: false }, ticks: { color: css("--muted"), maxRotation: 0, autoSkipPadding: 14 } },
                y: { min: 0, max: 100, grid: { color: css("--grid") }, ticks: { color: css("--muted") }, border: { display: false } } } }),
  });
}
registerView("#/load", "home", viewLoad);

registerDashCard("readiness", {
  title: "Prontezza e carico", group: "Recupero",
  async load() {
    const d = await dget("/api/load?days=28");
    const r = d.last_readiness, t = d.today;
    return `<a href="#/load">${dashValue(r ? `<span style="color:var(${readinessColor(r.readiness)})">${r.readiness}</span>` : "–", r ? "/100" : "",
      `${t.zone ? `<span style="color:var(${ZONE_COLOR[t.zone]})">${ZONE_LABEL[t.zone]}</span> · rapporto ${t.ratio}` : "carico: servono 4 settimane"}${d.alerts.length ? " · ⚠️" : ""}`)}</a>`;
  },
});

// ----- obiettivi nutrizionali -----
const GOAL_KEYS = [["calories", "Calorie", "kcal"], ["protein", "Proteine", "g"], ["carbs", "Carboidrati", "g"], ["fat", "Grassi", "g"], ["fiber", "Fibre", "g"]];

function goalBarsHtml(day, targets) {
  const rows = GOAL_KEYS.filter(([k]) => targets[k]);
  if (!rows.length) return "";
  return `<div class="goal-bars">${rows.map(([k, label, unit]) => {
    const pct = Math.round((day[k] / targets[k]) * 100);
    const over = k === "calories" && pct > 110;
    return `<div class="goal-row"><span>${label}</span>
      <div class="goal-track"><i style="width:${Math.min(100, pct)}%;background:var(${over ? "--z3" : pct >= 90 ? "--z2" : "--accent"})"></i></div>
      <b>${n0(day[k])}<small> / ${n0(targets[k])} ${unit}</small></b></div>`;
  }).join("")}</div>`;
}

function goalsDialog(current, onSaved) {
  const g = current.goals;
  const field = (k, label, step = 1) => `<label class="dash-field">${label}<input class="field" type="number" min="0" step="${step}" name="${k}" value="${g[k] ?? ""}"></label>`;
  dashDialog("Obiettivi nutrizionali", `
    ${field("calories", "Calorie al giorno (kcal)", 50)}
    ${field("protein_g_per_kg", `Proteine in g per kg di peso${current.weight_kg ? ` (peso: ${n1(current.weight_kg)} kg)` : " (serve un peso registrato)"}`, 0.1)}
    ${field("protein_g", "…oppure proteine in grammi fissi", 5)}
    ${field("carbs_g", "Carboidrati (g)", 5)}${field("fat_g", "Grassi (g)", 5)}${field("fiber_g", "Fibre (g)", 1)}
    <p class="muted">Lascia vuoto ciò che non vuoi monitorare. Se indichi i g/kg, valgono quelli.</p>
    <div class="actions"><button class="btn" data-close>Annulla</button><button class="btn primary" data-ok>Salva</button></div>`, (box, close) => {
    box.querySelector("[data-close]").onclick = close;
    box.querySelector("[data-ok]").onclick = async () => {
      const body = {};
      box.querySelectorAll("input").forEach((i) => { if (i.value !== "") body[i.name] = Number(i.value); });
      try { await sendJson("PUT", "/api/food/goals", body); close(); onSaved(); }
      catch (e) { alertBox("Obiettivi non salvati", e.message); }
    };
  });
}

async function mountGoals($el) {
  const d = await (await fetch("/api/food/goals?days=7")).json();
  const today = d.days[d.days.length - 1];
  const has = Object.values(d.targets).some((v) => v);
  $el.innerHTML = `<div class="card-head"><h2>Obiettivi di oggi</h2><button class="btn small" data-goals>${has ? "Modifica" : "Imposta obiettivi"}</button></div>
    ${has ? goalBarsHtml(today, d.targets) : `<p class="muted">Imposta calorie e proteine (anche in g per kg di peso) per vedere quanto ti manca ogni giorno.</p>`}
    ${d.alerts.map((a) => `<p class="err">⚠️ ${esc(a)}</p>`).join("")}`;
  $el.querySelector("[data-goals]").onclick = () => goalsDialog(d, () => route());
}

registerDashCard("nutrition_goals", {
  title: "Obiettivi nutrizionali", group: "Pasti",
  async load() {
    const d = await dget("/api/food/goals?days=7");
    if (!Object.values(d.targets).some((v) => v)) return `<a href="#/food">${dashEmpty("Nessun obiettivo: impostalo nella pagina Pasti")}</a>`;
    return `<a href="#/food">${goalBarsHtml(d.days[d.days.length - 1], d.targets)}${d.alerts.length ? `<div class="hint err">⚠️ proteine basse in un giorno di palestra</div>` : ""}</a>`;
  },
});

// ----- backup del database (in fondo alla pagina Altri dati) -----
async function mountBackups($el) {
  let list;
  try { list = await (await authFetch("/api/backups")).json(); }
  catch (e) { $el.innerHTML = `<h2>Backup del database</h2><p class="muted">${esc(e.message)}</p>`; return; }
  const size = (b) => `${(b / 1048576).toFixed(1)} MB`;
  $el.innerHTML = `<div class="card-head"><h2>Backup del database</h2><button class="btn small" data-now>Backup adesso</button></div>
    <p class="muted" style="margin-top:0">Ogni notte una copia in <code>${esc(list.dir)}</code>: si tengono gli ultimi 7 giorni e una copia a settimana per 4 settimane.</p>
    ${list.warning ? `<p class="err">⚠️ ${esc(list.warning)}</p>` : ""}
    ${list.backups.length ? `<table class="items"><tbody>${list.backups.map((b) => `<tr><td>${b.created ? dateFmt.format(new Date(b.created)) + " " + timeFmt.format(new Date(b.created)) : esc(b.name)}</td>
      <td class="muted">${esc(b.name.replace(/^health-\d{8}-\d{6}-?|\.db$/g, "").replace(/-/g, " "))}</td><td>${size(b.size)}</td>
      <td><button class="btn ghost small" data-restore="${esc(b.name)}">Ripristina</button></td></tr>`).join("")}</tbody></table>` : `<p class="muted">Ancora nessun backup.</p>`}`;
  $el.querySelector("[data-now]").onclick = async () => {
    try { await authFetch("/api/backups", { method: "POST" }); mountBackups($el); } catch (e) { alertBox("Backup non riuscito", e.message); }
  };
  $el.querySelectorAll("[data-restore]").forEach((b) => b.addEventListener("click", async () => {
    if (!(await modal({ title: "Ripristinare questo backup?", html: "Tutti i dati tornano com'erano in quel momento. Prima viene fatto un backup dello stato attuale, così puoi tornare indietro.", ok: "Ripristina" }))) return;
    try { const r = await (await authFetch(`/api/backups/${encodeURIComponent(b.dataset.restore)}/restore`, { method: "POST" })).json();
      await modal({ title: "Ripristinato", html: `Copia di sicurezza dello stato precedente: ${esc(r.safety_backup)}`, cancel: false }); route(); }
    catch (e) { alertBox("Ripristino non riuscito", e.message); }
  }));
}
