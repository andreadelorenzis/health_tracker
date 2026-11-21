// Corse: Panoramica (volume, elenco, periodi, record, andamento) e Andamenti (progressione per fascia di distanza).
import { html, signal, useState, ls, ss, todayKey, addDays, dateOf, weekStart, cap, n0, n1, n2, short, F, dur, pace, km, useApi, go,
  PageHead, Panel, Seg, Spark, Bars, Line, Kv, Wait, Loading } from "../lib.js";
import { DIST_LABEL } from "../acts.js";

const TABS = [["#/runs", "Panoramica"], ["#/runs/trends", "Andamenti"]];
const period = signal(ls.get("runsPeriod", "week"));
const metric = signal("km");
const bucketSel = signal(null);
const PER = 10;

function VolumePanel({ weekly, monthly }) {
  const p = period.value, m = metric.value, sel = bucketSel.value;
  let bs = (p === "week" ? weekly : monthly).buckets;
  if (p === "month") { const first = bs.findIndex((b) => b.runs > 0); bs = bs.slice(Math.max(0, Math.min(first, bs.length - 6))); }
  const vals = bs.map((b) => (m === "km" ? b.distance_m / 1000 : b.duration_s / 3600));
  const si = bs.findIndex((b) => b.period_start === sel?.start);
  const label = (b) => (p === "week" ? short(b.period_start) : F.monthY.format(dateOf(b.period_start)));
  const pick = (i) => {
    const b = bs[i], start = b.period_start.slice(0, 10);
    const end = p === "week" ? addDays(start, 6) : addDays(addMonthsKey(start, 1), -1);
    bucketSel.value = sel?.start === b.period_start ? null : { start: b.period_start, from: start, to: end, title: p === "week" ? `settimana del ${short(start)}` : F.monthLong.format(dateOf(start)) };
  };
  return html`<${Panel} title="Volume" right=${html`<div style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap">
      <${Seg} tiny value=${m} onChange=${(v) => (metric.value = v)} options=${[["km", "km"], ["time", "ore"]]} />
      <${Seg} tiny value=${p} onChange=${(v) => { period.value = v; ls.set("runsPeriod", v); bucketSel.value = null; }} options=${[["week", "settimane"], ["month", "mesi"]]} /></div>`}>
    <div class="chart-pad"><${Bars} labels=${bs.map(label)} series=${[{ label: m === "km" ? "km" : "ore", color: "var(--accent)", values: vals }]} height=${190} highlightLast
        fmt=${n1} unit=${m === "km" ? " km" : " h"} every=${bs.length > 14 ? 2 : 1} onPick=${pick} selected=${si >= 0 ? si : null} />
      <div class="legend"><span>Clic su una barra per vedere solo le corse di quel periodo.</span></div></div><//>`;
}
const addMonthsKey = (k, n) => { const d = dateOf(k.slice(0, 7) + "-01"); d.setMonth(d.getMonth() + n); return d.toISOString().slice(0, 10); };

function RunsTable() {
  const sel = bucketSel.value;
  const [page, setPage] = useState(Number(ss.get("runsPage", 0)) || 0);
  const pg = sel ? 0 : page;
  const r = useApi(sel ? `/api/runs?start=${sel.from}&end=${sel.to}&limit=200` : `/api/runs?limit=${PER}&offset=${pg * PER}`, { keep: true });
  const d = r.data, pages = d ? Math.max(1, Math.ceil(d.total / PER)) : 1;
  const set = (p) => { setPage(p); ss.set("runsPage", String(p)); };
  return html`<${Panel} title=${sel ? html`Corse · <small>${sel.title}</small>` : "Tutte le corse"} right=${html`<span class="right">${d ? d.total ?? d.runs.length : ""}</span>${sel && html`<button class="btn sm" onClick=${() => (bucketSel.value = null)}>Mostra tutte</button>`}`}>
    ${!d ? html`<div class="empty">Caricamento…</div>` : html`<div class="scroll"><table class="wide">
      <thead><tr><th>Data</th><th></th><th class="n">Distanza</th><th class="n">Durata</th><th class="n">Passo</th><th class="n">FC media</th><th class="n">Dislivello</th></tr></thead>
      <tbody>${d.runs.length ? d.runs.map((x) => html`<tr class="hov link" key=${x.id} onClick=${() => { ss.set("lastList", "#/runs"); go(`#/run/${x.id}`); }}>
        <td>${cap(F.wd.format(dateOf(x.local_start)))} <span class="muted mono">${x.local_start.slice(11, 16)}</span></td>
        <td>${x.title || ""}${x.exercise_type === "treadmill" ? html`<span class="tag">tapis roulant</span>` : x.has_route ? html`<span class="tag">GPS</span>` : ""}</td>
        <td class="n">${km(x.distance_m)} km</td><td class="n">${dur(x.duration_s)}</td><td class="n">${pace(x.pace_s_per_km)} /km</td><td class="n">${x.avg_hr ? `${n0(x.avg_hr)} bpm` : "–"}</td><td class="n">${x.elevation_gain_m ? `${n0(x.elevation_gain_m)} m` : "–"}</td></tr>`)
        : html`<tr><td colspan="7" class="muted">Nessuna corsa in questo periodo.</td></tr>`}</tbody></table></div>
      ${!sel && pages > 1 && html`<div class="hintline pager"><button class="btn sm" disabled=${pg === 0} onClick=${() => set(pg - 1)}>‹ Più recenti</button>
        <span class="mono">${pg * PER + 1}–${Math.min(d.total, pg * PER + d.runs.length)} di ${d.total}</span><button class="btn sm" disabled=${pg >= pages - 1} onClick=${() => set(pg + 1)}>Meno recenti ›</button></div>`}`}<//>`;
}

function PeriodsPanel({ weekly, last }) {
  const c = weekly.current, prev = weekly.buckets[weekly.buckets.length - 2];
  const row = (label, s, hint) => html`<tr><td>${label}</td><td class="n"><b>${km(s.distance_m)}</b> km</td><td class="n muted">${s.runs} ${s.runs === 1 ? "corsa" : "corse"}</td></tr>${hint && html`<tr class="goal"><td colspan="3" style="padding-top:0">${hint}</td></tr>`}`;
  return html`<${Panel} title="Periodi"><table><tbody>
    ${row("Questa settimana", c.week, prev ? `la scorsa ${km(prev.distance_m)} km in ${prev.runs} ${prev.runs === 1 ? "corsa" : "corse"}` : null)}${row("Questo mese", c.month)}${row("Quest'anno", c.year, `${n0(c.year.duration_s / 3600)} ore di corsa`)}
    ${last && html`<tr class="hov link" onClick=${() => { ss.set("lastList", "#/runs"); go(`#/run/${last.id}`); }}><td>Ultima corsa</td><td class="n"><b>${km(last.distance_m)}</b> km</td><td class="n muted">${short(last.local_start)}</td></tr>`}
  </tbody></table><//>`;
}
function RecordsPanel({ rec }) {
  const open = (id) => { ss.set("lastList", "#/runs"); go(`#/run/${id}`); };
  return html`<${Panel} title="Record personali"><table><tbody>
    ${rec.best_efforts.map((e) => html`<tr class="hov link" onClick=${() => e.run_id && open(e.run_id)}><td>${DIST_LABEL[e.distance_m] || `${e.distance_m} m`}</td><td class="n"><b>${dur(e.time_s)}</b></td>
      <td class="n muted">${pace((e.time_s * 1000) / e.distance_m)} /km</td><td class="n muted small">${e.estimated ? html`<span class="tag est">stimato</span>` : short(e.date)}</td></tr>`)}
    ${rec.longest_run && html`<tr class="hov link" onClick=${() => open(rec.longest_run.id)}><td>Più lunga</td><td class="n"><b>${km(rec.longest_run.distance_m)}</b> km</td><td class="n muted">${pace(rec.longest_run.pace_s_per_km)} /km</td><td class="n muted small">${short(rec.longest_run.local_start)}</td></tr>`}
  </tbody></table><//>`;
}
function TrendPanel({ trend }) {
  const w0 = weekStart(todayKey());
  const weeks = Array.from({ length: 16 }, (_, i) => { const s = addDays(w0, -7 * (15 - i)), l = trend.filter((r) => r.date >= s && r.date <= addDays(s, 6)); return { s, l }; }).filter((w) => w.l.length);
  if (weeks.length < 2) return null;
  const wavg = (l, k) => { const v = l.filter((r) => r[k]); return v.length ? v.reduce((a, r) => a + r[k], 0) / v.length : null; };
  const pc = weeks.map((w) => ({ key: w.s, v: w.l.reduce((a, r) => a + r.pace_s_per_km * r.distance_m, 0) / w.l.reduce((a, r) => a + r.distance_m, 0), label: short(w.s) }));
  const hr = weeks.map((w) => ({ key: w.s, v: wavg(w.l, "avg_hr"), label: short(w.s) }));
  const box = (title, data, fmt, unit) => html`<div class="pad" style="padding-bottom:4px"><div style="display:flex;justify-content:space-between;font-size:.84rem"><span>${title}</span>
    <span class="mono"><b>${fmt(data[data.length - 1].v)}</b>${unit} <span class="muted">· era ${fmt(data[0].v)}</span></span></div><${Spark} data=${data} height=${64} min0=${false} fmt=${fmt} unit=${unit} /></div>`;
  return html`<${Panel} cls="clickable" title="Andamento" right=${html`<a class="right" href="#/runs/trends" style="text-decoration:none">tutti gli andamenti →</a>`}>
    <div onClick=${() => go("#/runs/trends")} title="Apri gli andamenti">${box("Passo medio", pc, pace, " /km")}${hr.some((x) => x.v) ? box("FC media", hr, n0, " bpm") : ""}</div>
    <div class="hintline">Medie per settimana, ultime 16. Clic per passo, FC ed efficienza per distanza.</div><//>`;
}

export function Runs() {
  const r = useApi(["/api/stats/summary?period=week&count=16", "/api/stats/summary?period=month&count=24", "/api/stats/records", "/api/runs?limit=1", "/api/stats/trend"]);
  return html`<${Wait} r=${r}>${([weekly, monthly, rec, latest, trend]) => !latest.total
    ? html`<${PageHead} title="Corse" tabs=${TABS} current="#/runs" /><div class="panel empty-big">Nessuna corsa ancora. Importa lo storico dall'export di Samsung Health oppure sincronizza dall'app Android.</div>`
    : html`<${PageHead} title="Corse" tabs=${TABS} current="#/runs" sub="${weekly.all_time.runs} corse · ${km(weekly.all_time.distance_m)} km in totale · ${n0(weekly.all_time.duration_s / 3600)} ore · passo medio ${pace(weekly.all_time.pace_s_per_km)} /km" />
      <div class="cols"><div class="stack"><${VolumePanel} weekly=${weekly} monthly=${monthly} /><${RunsTable} /></div>
        <aside class="side"><${PeriodsPanel} weekly=${weekly} last=${latest.runs[0]} /><${RecordsPanel} rec=${rec} /><${TrendPanel} trend=${trend} /></aside></div>`}<//>`;
}

// =================== Andamenti ===================
// in ordine: le chiavi numeriche di un oggetto andrebbero prima di «Tutte»
const BANDS = [["all", "Tutte", 0, 1e9], ["5", "~5 km", 4000, 7500], ["10", "~10 km", 7500, 12500], ["15", "~15 km", 12500, 18000], ["21", "Mezza e oltre", 18000, 1e9]];
const band = signal(String(ls.get("trendBand", "all")));
const span = signal(Number(ls.get("trendSpan", 182)));
const rolling = (pts, k = 5) => pts.map((p, i) => { const w = pts.slice(Math.max(0, i - k + 1), i + 1); return [p[0], w.reduce((s, q) => s + q[1], 0) / w.length]; });
const eff = (r) => (r.avg_hr ? ((1000 / r.pace_s_per_km) * 60) / r.avg_hr : null);   // metri al minuto per battito

export function Trends() {
  const r = useApi("/api/stats/trend");
  const b = band.value, sp = span.value, t = todayKey(), start = sp ? addDays(t, -sp + 1) : "2000-01-01";
  return html`<${PageHead} title="Corse" tabs=${TABS} current="#/runs/trends" sub="Come cambiano passo, frequenza cardiaca ed efficienza nelle corse di distanza simile." />
    <div style="display:flex;gap:8px;flex-wrap:wrap"><${Seg} value=${String(b)} onChange=${(v) => { band.value = v; ls.set("trendBand", v); }} label="Distanza" options=${BANDS.map(([k, l]) => [k, l])} />
      <${Seg} value=${sp} onChange=${(v) => { span.value = v; ls.set("trendSpan", String(v)); }} label="Periodo" options=${[[91, "3 mesi"], [182, "6 mesi"], [365, "1 anno"], [0, "Tutto"]]} /></div>
    <${Wait} r=${r}>${(trend) => { const [, , lo, hi] = BANDS.find((x) => x[0] === String(b)) || BANDS[0];
      // solo passi plausibili per una corsa (tra 3 e 15 min/km): una sosta lasciata registrata non deve schiacciare i grafici
      const list = trend.filter((x) => x.distance_m >= lo && x.distance_m < hi && x.date >= start && x.pace_s_per_km >= 180 && x.pace_s_per_km <= 900);
      if (list.length < 2) return html`<div class="panel empty-big">Poche corse in questa fascia e in questo periodo.</div>`;
      const day0 = dateOf(list[0].date), X = (d) => Math.round((dateOf(d) - day0) / 864e5), xDate = (x) => short(addDays(list[0].date, Math.round(x)));
      const firstM = list.filter((x) => X(x.date) < 31), lastM = list.filter((x) => X(x.date) > X(list[list.length - 1].date) - 31);
      const avg = (l, f) => { const v = l.map(f).filter((y) => y != null); return v.length ? v.reduce((a, y) => a + y, 0) / v.length : null; };
      const delta = (a, c, fmt, better) => { if (a == null || c == null || firstM === lastM) return ""; const d = c - a, good = better === "down" ? d < 0 : d > 0; return html`<small style="color:${Math.abs(d) < 1e-9 ? "var(--muted)" : good ? "var(--ok)" : "var(--warn)"}"> ${d > 0 ? "+" : "−"}${fmt(Math.abs(d))}</small>`; };
      const p0 = avg(firstM, (x) => x.pace_s_per_km), p1 = avg(lastM, (x) => x.pace_s_per_km), h0 = avg(firstM, (x) => x.avg_hr), h1 = avg(lastM, (x) => x.avg_hr), e0 = avg(firstM, eff), e1 = avg(lastM, eff);
      const chart = (title, f, opts, note) => { const pts = list.map((x) => [X(x.date), f(x)]).filter((p) => p[1] != null); return html`<${Panel} title=${title} right=${note && html`<span class="right">${note}</span>`}><div class="chart-pad">
        ${pts.length > 1 ? html`<${Line} series=${[{ points: rolling(pts), color: "var(--accent)" }, { points: pts, color: "color-mix(in srgb, var(--accent) 45%, transparent)", dots: true }]} height=${190} xFmt=${xDate} ...${opts} />
          <div class="legend"><span>Ogni punto è una corsa; la linea è la media delle ultime 5, per vedere la tendenza senza gli sbalzi di una singola uscita.</span></div>` : html`<div class="empty">Dati insufficienti.</div>`}</div><//>`; };
      const months = [...new Set(list.map((x) => x.date.slice(0, 7)))].slice(-12);
      return html`<${Kv} wide items=${[["Corse", list.length], ["Km", n0(list.reduce((a, x) => a + x.distance_m, 0) / 1000)], ["Passo medio", html`${pace(p1)}${delta(p0, p1, (v) => `${n0(v)} s/km`, "down")}`],
          ["FC media", html`${n0(h1)} bpm${delta(h0, h1, (v) => `${n0(v)} bpm`, "down")}`], ["Efficienza", html`${n2(e1)} m/batt.${delta(e0, e1, n2, "up")}`]]} />
        <p class="note" style="margin-top:-6px">Le variazioni confrontano il primo e l'ultimo mese del periodo. Efficienza = metri al minuto per battito: più alta vuol dire più veloce a parità di sforzo.</p>
        <div class="grid2">${chart("Passo", (x) => x.pace_s_per_km, { yFmt: pace, unit: " /km", reverse: true }, "più in alto è più veloce")}${chart("FC media", (x) => x.avg_hr, { unit: " bpm" })}</div>
        <div class="grid2">${chart("Efficienza aerobica", eff, { yFmt: n2, unit: " m/batt." }, "più alta, meglio")}${chart("Distanza", (x) => x.distance_m / 1000, { yFmt: n1, unit: " km" })}</div>
        <${Panel} title="Mese per mese"><div class="scroll"><table>
          <thead><tr><th>Mese</th><th class="n">Corse</th><th class="n">Km</th><th class="n">Passo medio</th><th class="n">FC media</th><th class="n">Efficienza</th></tr></thead>
          <tbody>${months.reverse().map((m) => { const l = list.filter((x) => x.date.startsWith(m)), kmTot = l.reduce((a, x) => a + x.distance_m, 0);
            return html`<tr><td>${cap(F.monthLong.format(dateOf(m + "-01")))}</td><td class="n">${l.length}</td><td class="n">${n1(kmTot / 1000)}</td><td class="n">${pace(l.reduce((a, x) => a + x.pace_s_per_km * x.distance_m, 0) / kmTot)} /km</td>
              <td class="n">${n0(avg(l, (x) => x.avg_hr))}</td><td class="n">${n2(avg(l, eff))}</td></tr>`; })}</tbody></table></div><//>`; }}<//>`;
}
