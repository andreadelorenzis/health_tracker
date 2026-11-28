// Pasti → Analisi: punteggio, medie contro obiettivo, andamento, tipo di pasto, più frequenti, integratori, report IA.
import { html, signal, useState, useEffect, ls, n0, n1, short, addDays, todayKey, useApi, go, fail, PageHead, Panel, Seg, Spark, Bars, HBars, Wait, Loading } from "../lib.js";
import { MACROS, LABEL, UNIT, MEAL_TYPES, fmtK, qty, daily, goals, loadFood } from "./food_common.js";
import { TABS, day } from "./food.js";
import { Report } from "../report.js";

const period = signal(ls.get("foodStatsPeriod", "week"));
const macro = signal(ls.get("foodStatsMacro", "calories"));
const topBy = signal(ls.get("foodStatsTop", "food"));
const GOAL_LABEL = { healthy: "dieta sana", cut: "dimagrire", maintain: "mantenere il peso", bulk: "mettere su massa" };
const scoreColor = (v) => (v == null ? "var(--muted)" : v >= 75 ? "var(--ok)" : v >= 50 ? "var(--warn)" : "var(--danger)");
const TYPE_COLOR = { colazione: "var(--t-colazione)", "spuntino mattina": "var(--t-sp-mattina)", pranzo: "var(--t-pranzo)", "spuntino pomeriggio": "var(--t-spuntino)", cena: "var(--t-cena)", "spuntino sera": "var(--t-sp-sera)", altro: "var(--muted)" };

function ScorePanel() {
  const r = useApi("/api/food/score?weeks=12");
  const [sel, setSel] = useState(null);
  if (!r.data) return html`<${Panel} title="Punteggio dell'alimentazione"><div class="empty">${r.error ? r.error.message : "Caricamento…"}</div><//>`;
  const d = r.data, scored = d.weeks.filter((w) => w.total != null);
  if (!scored.length) return html`<${Panel} title="Punteggio dell'alimentazione"><div class="empty">Serve almeno una settimana con ${d.min_days} giorni registrati.</div><//>`;
  const w = d.weeks.find((x) => x.week_start === (sel || scored[scored.length - 1].week_start));
  const comps = (list) => list.map((c) => html`<div class="comp"><span>${c.label}</span><span class="track"><span style="width:${(c.score / c.max) * 100}%;background:${scoreColor((c.score / c.max) * 100)}"></span></span>
    <span class="v">${n1(c.score)}<span class="muted">/${c.max}</span></span><span class="d">${c.key === "macro" ? c.target : `${n1(c.value)} ${c.unit} · obiettivo ${c.target}`}</span></div>`);
  return html`<${Panel} title="Punteggio dell'alimentazione" right=${html`<select class="field" style="margin-left:auto" value=${w.week_start} onChange=${(e) => setSel(e.target.value)} aria-label="Settimana">
      ${[...scored].reverse().map((x) => html`<option value=${x.week_start}>settimana del ${x.label}${x.current ? " (in corso)" : ""}</option>`)}</select>`}>
    <div class="score-top">
      <div class="score-big" style="color:${scoreColor(w.total)}">${w.total}<small>/100</small></div>
      <div class="score-subs"><div>Alimentazione sana<b style="color:${scoreColor(w.health?.score)}">${w.health?.score ?? "–"}</b></div>
        <div>Obiettivo: ${GOAL_LABEL[d.goal] || d.goal}<b style="color:${scoreColor(w.goal?.score)}">${w.goal?.score ?? "–"}</b></div>
        <div class="muted small">${w.logged_days} giorni registrati · voto = metà sano + metà obiettivo</div></div>
      <div class="spark-wrap"><${Spark} data=${d.weeks.map((x) => ({ key: x.week_start, v: x.total, label: x.label }))} selected=${w.week_start} onPick=${(k) => d.weeks.find((x) => x.week_start === k)?.total != null && setSel(k)} height=${86} unit="/100" /></div>
    </div>
    <details class="more"><summary>Dettaglio dei punti</summary><div class="pad" style="display:grid;gap:12px">
      ${w.health && html`<div><div class="lab-up">Alimentazione sana · 10 componenti, quantità per 1000 kcal</div>${comps(w.health.components)}</div>`}
      ${w.goal && html`<div><div class="lab-up">Obiettivo · ${GOAL_LABEL[d.goal] || d.goal}</div>${comps(w.goal.components || [])}${w.goal.note && html`<p class="note">${w.goal.note}</p>`}</div>`}
      <p class="note">Criteri dall'Healthy Eating Index 2020, dall'AHEI-2010 e dal DQI-I; proteine e andamento del peso secondo le raccomandazioni per lo sport (ISSN, Helms 2014, Morton 2018, Iraki 2019). Contano solo grammi per gruppo alimentare e valori nutrizionali. Tipo di obiettivo e calorie si impostano negli obiettivi, nel Registro.</p>
    </div></details><//>`;
}

function SummaryPanel({ s }) {
  const span = s.span_days === 7 ? "7 giorni" : "30 giorni";
  return html`<${Panel} title=${html`Ultimi ${span} <small>(${s.logged_days} giorni registrati)</small>`}>
    ${s.logged_days ? html`<div class="scroll"><table>
      <thead><tr><th></th><th class="n">Media/giorno</th><th class="n">Obiettivo</th><th class="n">%</th><th class="n">vs prima</th></tr></thead>
      <tbody>${s.rows.map((r) => { const ok = r.target_pct == null ? null : r.key === "calories" ? Math.abs(r.target_pct - 100) <= 10 : r.target_pct >= 90; return html`<tr>
        <td>${LABEL[r.key]}</td><td class="n"><b>${fmtK(r.key, r.avg)}</b> <span class="muted">${UNIT[r.key]}</span></td><td class="n muted">${r.target ? fmtK(r.key, r.target) : "–"}</td>
        <td class="n" style="color:${ok == null ? "var(--muted)" : ok ? "var(--ok)" : "var(--warn)"}">${r.target_pct != null ? `${r.target_pct}%` : "–"}</td>
        <td class="n ${r.delta_pct == null || Math.abs(r.delta_pct) < 5 ? "muted" : ""}">${r.delta_pct == null ? "–" : `${r.delta_pct > 0 ? "+" : ""}${r.delta_pct}%`}${r.previous != null ? html` <small class="muted">(${fmtK(r.key, r.previous)})</small>` : ""}</td></tr>`; })}</tbody></table></div>`
      : html`<div class="empty">Nessun pasto registrato negli ultimi ${span}.</div>`}
    <div class="hintline">Medie sui giorni registrati: un giorno senza pasti segnati non conta come digiuno.</div><//>`;
}

function TrendPanel({ t }) {
  const k = macro.value, per = period.value;
  return html`<${Panel} title="Andamento" right=${html`<div style="margin-left:auto"><${Seg} tiny value=${k} onChange=${(v) => { macro.value = v; ls.set("foodStatsMacro", v); }} label="Valore" options=${MACROS.map((m) => [m, m === "calories" ? "kcal" : LABEL[m].slice(0, 4) + "."])} /></div>`}>
    <div class="chart-pad"><div class="muted small" style="margin-bottom:6px">${LABEL[k]}: media al giorno per ${per === "week" ? "settimana" : "mese"}${t.targets[k] ? ", tratteggio = obiettivo" : ""}</div>
      <${Spark} data=${t.periods.map((p) => ({ key: p.start, v: p[k], label: p.label }))} goal=${t.targets[k]} height=${170} fmt=${(v) => fmtK(k, v)} unit=" ${UNIT[k]}" min0=${false} /></div><//>`;
}
function TypesPanel({ t }) {
  const types = Object.keys(TYPE_COLOR).filter((ty) => t.periods.some((p) => p.by_type[ty]));
  return html`<${Panel} title="Calorie per tipo di pasto"><div class="chart-pad">
    <${Bars} labels=${t.periods.map((p) => p.label)} series=${types.map((ty) => ({ label: ty, color: TYPE_COLOR[ty], values: t.periods.map((p) => p.by_type[ty] || 0) }))} height=${190} every=${2} unit=" kcal" />
    <div class="legend">${types.map((ty) => html`<span><i style="background:${TYPE_COLOR[ty]}"></i>${ty}</span>`)}<span>· media giornaliera</span></div></div><//>`;
}
function TopPanel() {
  const by = topBy.value, r = useApi(`/api/food/stats/top?by=${by}&days=90`, { keep: true });
  const rows = (r.data?.rows || []).map((x) => ({ label: x.name, value: x.count, hint: by === "food" ? `${n0(x.grams)} g` : `${n0(x.kcal)} kcal${x.saved ? " · salvato" : ""}` }));
  return html`<${Panel} title=${html`Più frequenti <small>(90 giorni)</small>`} right=${html`<div style="margin-left:auto"><${Seg} tiny value=${by} onChange=${(v) => { topBy.value = v; ls.set("foodStatsTop", v); }} options=${[["food", "Alimenti"], ["meal", "Pasti"]]} /></div>`}>
    <div class="chart-pad">${rows.length ? html`<${HBars} rows=${rows} fmt=${(v) => `${v}×`} />` : html`<div class="empty">${r.data ? (by === "meal" ? "Nessun pasto ripetuto almeno due volte." : "Nessun alimento registrato.") : "Caricamento…"}</div>`}</div><//>`;
}
function SuppCalendar() {
  const r = useApi("/api/food/stats/supplements?days=56");
  if (!r.data) return null;
  const s = r.data;
  if (!s.rows.length) return html`<${Panel} title="Integratori"><div class="empty">Nessun integratore registrato nelle ultime ${s.days / 7} settimane.</div><//>`;
  const days = Array.from({ length: s.days }, (_, i) => addDays(s.to, i - s.days + 1));
  return html`<${Panel} title=${html`Integratori <small>(ultime ${s.days / 7} settimane)</small>`}><div class="pad cal">
    ${s.rows.map((x) => { const set = new Set(x.days); return html`<div class="cal-row"><div class="nm"><b>${x.name}</b><small>${x.adherence_pct}% · ${x.taken} giorni · ${qty(x.avg_amount, x.unit)}</small></div>
      <div class="cells" style="grid-template-columns:repeat(${s.days},minmax(0,1fr))">${days.map((d) => html`<i class=${set.has(d) ? "on" : d < x.since ? "pre" : ""} title="${short(d)}${set.has(d) ? ": preso" : ""}"></i>`)}</div></div>`; })}
    <p class="note">Ogni quadratino è un giorno, oggi è a destra. La costanza conta i giorni dal primo in cui compare nel periodo.</p></div><//>`;
}

// calorie giorno per giorno; clic su un giorno = lo apre nel Registro
const kcalPeriod = signal(Number(ls.get("kcalPeriod", 30)));
function KcalChart() {
  useEffect(() => { if (!daily.value) loadFood().catch((e) => fail("Pasti non caricati", e)); }, []);
  const per = kcalPeriod.value, g = goals.value, days = daily.value, today = todayKey();
  if (!days) return html`<${Panel} title="Calorie per giorno"><${Loading} /><//>`;
  const list = days.slice(-per).map((x) => ({ key: x.date, v: x.calories, label: x.date === today ? "oggi" : short(x.date) }));
  const logged = list.filter((x) => x.v > 0), avg = logged.length ? logged.reduce((s, x) => s + x.v, 0) / logged.length : null;
  return html`<${Panel} title="Calorie per giorno" right=${html`<span class="right">${avg != null ? `media ${n0(avg)} kcal` : ""}</span><${Seg} tiny value=${per} onChange=${(v) => { kcalPeriod.value = v; ls.set("kcalPeriod", String(v)); }} label="Periodo" options=${[[14, "14 gg"], [30, "30 gg"], [90, "90 gg"]]} />`}>
    <div class="chart-pad"><${Spark} data=${list} goal=${g.calories} height=${150} onPick=${(d) => { day.value = d; go("#/food"); }} unit=" kcal" />
      <div class="muted" style="font-size:.75rem;margin-top:4px">Tratteggio: obiettivo. Media sui giorni registrati. Clic su un giorno per aprirlo nel Registro.</div></div><//>`;
}

export function Stats() {
  const per = period.value;
  const r = useApi([`/api/food/stats/trends?period=${per}&n=12`, `/api/food/stats/summary?period=${per}`], { keep: true });
  return html`<${PageHead} title="Pasti" tabs=${TABS} current="#/food/stats" sub="Come cambia la tua alimentazione nel tempo." />
    <${ScorePanel} />
    <${KcalChart} />
    <div><${Seg} value=${per} onChange=${(v) => { period.value = v; ls.set("foodStatsPeriod", v); }} label="Periodo" options=${[["week", "Settimane"], ["month", "Mesi"]]} /></div>
    <${Wait} r=${r}>${([t, s]) => html`<div class="grid2"><${SummaryPanel} s=${s} /><${TrendPanel} t=${t} /></div>
      <div class="grid2"><${TypesPanel} t=${t} /><${TopPanel} /></div>`}<//>
    <${SuppCalendar} /><${Report} base="/api/nutrition" title="Report dell'alimentazione" />`;
}
