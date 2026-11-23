// Sonno: notte selezionata (ipnogramma), fasi e orari per notte, medie, recupero notturno, elenco.
import { html, signal, useState, useEffect, useWidth, ls, todayKey, addDays, dateOf, cap, n0, n1, short, F, hmin, clock, useApi, getJson,
  PageHead, Panel, Seg, Ring, Meter, Spark, Bars, Kv, Loading, ErrorBox, usePage, SvgTip, Dialog, send, fail, ask, notify } from "../lib.js";

const STAGES = [
  { k: "awake", label: "Sveglio", color: "var(--s-awake)", range: [0, 10] },
  { k: "rem", label: "REM", color: "var(--s-rem)", range: [20, 25] },
  { k: "light", label: "Leggero", color: "var(--s-light)", range: [45, 55] },
  { k: "deep", label: "Profondo", color: "var(--s-deep)", range: [13, 23] },
];
const scoreColor = (v) => (v == null ? "var(--muted)" : v >= 80 ? "var(--ok)" : v >= 65 ? "var(--warn)" : "var(--danger)");
const minOf = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };
// orario in minuti su un asse che parte da mezzogiorno: le 23:30 e le 03:10 restano in ordine
const axisMin = (hhmm) => { const v = minOf(hhmm); return v < 12 * 60 ? v + 24 * 60 : v; };
const hhmm = (min) => { const m = ((Math.round(min) % 1440) + 1440) % 1440; return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };

const selected = signal(null);
const manual = signal(null);   // finestra per inserire un sonno a mano

// sonno che l'orologio non ha registrato: orari locali, minuti svegli facoltativi
function ManualDialog() {
  const d = manual.value;
  if (!d) return null;
  const set = (k) => (e) => (manual.value = { ...d, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const bed = d.start && d.end ? (new Date(d.end) - new Date(d.start)) / 60000 : 0;
  const save = async () => {
    try {
      const s = await send("POST", "/api/sleep", { start: d.start, end: d.end, awake_min: Number(d.awake) || 0, ...(d.nap ? { is_nap: true } : {}) });
      manual.value = null; selected.value = s.id; notify("Sonno aggiunto");
    } catch (e) { fail("Non salvato", e); }
  };
  return html`<${Dialog} title="Sonno inserito a mano" onClose=${() => (manual.value = null)} onSubmit=${save}>
    <p class="muted small" style="margin:0">Per le notti senza orologio. Senza fasi: conta solo per durata e orari.</p>
    <label>Addormentato <input class="field" type="datetime-local" required value=${d.start} onInput=${set("start")} /></label>
    <label>Sveglio <input class="field" type="datetime-local" required value=${d.end} onInput=${set("end")} /></label>
    <label>Minuti svegli a letto (facoltativo) <input class="field" type="number" min="0" step="5" value=${d.awake} onInput=${set("awake")} placeholder="0" /></label>
    <label style="display:flex;gap:6px;align-items:center"><input type="checkbox" checked=${d.nap} onChange=${set("nap")} /> È un pisolino</label>
    ${bed > 0 && html`<div class="muted small">A letto ${hmin(bed)}${Number(d.awake) > 0 ? `, dormito ${hmin(bed - Number(d.awake))}` : ""}</div>`}
    <div class="actions"><button type="button" class="btn" onClick=${() => (manual.value = null)}>Annulla</button><button class="btn primary">Aggiungi</button></div><//>`;
}
const openManual = () => { const t = todayKey(); manual.value = { start: `${addDays(t, -1)}T23:30`, end: `${t}T07:00`, awake: "", nap: false }; };
const ManualLink = () => html`<button type="button" class="linkbtn" style="font-weight:500;color:var(--muted);padding:0" onClick=${openManual}>inserisci un sonno a mano</button>`;
const range = signal(Number(ls.get("sleepRange", 30)));

function Hypnogram({ d }) {
  const [hov, setHov] = useState(null);
  if (!d.stages?.length) return html`<div class="empty">Per questo sonno non ci sono le fasi: solo inizio, fine e durata.</div>`;
  const W = 640, row = 26, H = row * 4 + 26, total = d.in_bed_min || d.duration_min || 1, x = (m) => 74 + (m / total) * (W - 82);
  const start = minOf(clock(d.local_start)), ticks = [];
  for (let t = Math.ceil(start / 60) * 60; t <= start + total; t += 60) if (t - start > total * 0.06 && start + total - t > total * 0.06) ticks.push(t);   // non sopra gli orari di inizio e fine
  return html`<div class="scroll"><svg class="hypno" viewBox="0 0 ${W} ${H}" style="min-width:520px" role="img" aria-label="Fasi del sonno">
    ${STAGES.map((st, r) => html`<text x="0" y=${r * row + row / 2 + 4} class="lab">${st.label}</text><line x1="74" x2=${W - 8} y1=${r * row + row - 0.5} y2=${r * row + row - 0.5} stroke="var(--rule-soft)" />`)}
    ${ticks.map((t) => html`<line x1=${x(t - start)} x2=${x(t - start)} y1="0" y2=${row * 4} stroke="var(--rule-soft)" /><text x=${x(t - start)} y=${H - 8} text-anchor="middle">${hhmm(t).slice(0, 2)}</text>`)}
    ${d.stages.map((g) => { const r = STAGES.findIndex((st) => st.k === g.stage); if (r < 0) return null; return html`<rect x=${x(g.start_min)} y=${r * row + 4} width=${Math.max(1.2, x(g.end_min) - x(g.start_min))} height=${row - 8} rx="2" fill=${STAGES[r].color} style="cursor:default"
      onMouseEnter=${() => setHov({ x: (x(g.start_min) + x(g.end_min)) / 2, y: r * row + 4, lines: [STAGES[r].label, `${hhmm(start + g.start_min)}–${hhmm(start + g.end_min)} · ${Math.round(g.end_min - g.start_min)} min`] })} onMouseLeave=${() => setHov(null)} />`; })}
    <text x="74" y=${H - 8} class="edge">${clock(d.local_start)}</text><text x=${W - 8} y=${H - 8} text-anchor="end" class="edge">${clock(d.local_end)}</text>
    ${hov && html`<${SvgTip} x=${hov.x} y=${hov.y + 4} W=${W} lines=${hov.lines} />`}</svg></div>`;
}
const nightTitle = (s) => s.is_nap ? `Pisolino di ${F.wd.format(dateOf(s.night))}` : `Notte tra ${F.wd.format(dateOf(addDays(s.night, -1))).split(" ")[0]} e ${F.wd.format(dateOf(s.night))}`;

function NightPanel({ id, metrics }) {
  const r = useApi(id ? `/api/sleep/${id}` : null);
  if (!r.data) return html`<${Panel} title="Notte"><div class="empty">${r.error ? r.error.message : "Caricamento…"}</div><//>`;
  const d = r.data, tot = d.in_bed_min || d.duration_min || 1;
  const m = (k, unit, dec = 0) => { const p = metrics?.[k]?.points.find((x) => x.t === d.night); return p ? `${dec ? n1(p.v) : n0(p.v)} ${unit}` : "–"; };
  const del = async () => {
    if (!(await ask({ title: "Eliminare questo sonno inserito a mano?", ok: "Elimina", danger: true }))) return;
    try { await send("DELETE", `/api/sleep/${d.id}`); selected.value = null; } catch (e) { fail("Non eliminato", e); }
  };
  return html`<${Panel} title=${nightTitle(d)} right=${html`${d.source === "manual" && html`<span class="tag est" title="Inserito a mano: orari e durata, senza fasi">stimato</span><button type="button" class="linkbtn" style="color:var(--muted);font-weight:500;padding:0" onClick=${del}>elimina</button>`}<span class="right mono">${clock(d.local_start)} → ${clock(d.local_end)}</span>`}>
    <div class="pad" style="display:grid;gap:12px">
      <${Hypnogram} d=${d} />
      ${d.stages?.length > 0 && html`<div class="stage-legend">${STAGES.map((st) => html`<span><i style="background:${st.color}"></i>${st.label} <b class="mono">${hmin(d[`${st.k}_min`])}</b> <span class="muted mono">${n0(((d[`${st.k}_min`] || 0) / tot) * 100)}%</span></span>`)}</div>`}
      ${!d.is_nap && html`<${Kv} items=${[["Tempo a letto", hmin(d.in_bed_min)], ["Efficienza", d.efficiency ? `${n0(d.efficiency)}%` : "–"], ["FC nel sonno", m("sleeping_hr", "bpm")], ["HRV nel sonno", m("sleeping_hrv", "ms")],
        ["Respirazione", m("respiratory_rate", "atti/min", 1)], d.mental_recovery != null && ["Recupero mentale", n0(d.mental_recovery)], d.physical_recovery != null && ["Recupero fisico", n0(d.physical_recovery)]]} />`}
    </div><//>`;
}

function NightCard({ list, avg30 }) {
  const idx = list.findIndex((x) => x.id === selected.value), s = list[idx];
  if (!s) return null;
  const move = (dir) => { const n = list[idx + dir]; if (n) selected.value = n.id; };
  const t = todayKey(), asleep = s.duration_min;
  return html`<section class="panel">
    <div class="daynav"><button class="arrow" onClick=${() => move(1)} disabled=${idx >= list.length - 1} aria-label="Sonno prima" title="Sonno prima">‹</button>
      <span class="d">${s.night === t ? "Stanotte" : s.night === addDays(t, -1) ? "La notte scorsa" : cap(F.wd.format(dateOf(s.night)))}<small>${s.is_nap ? "pisolino" : `risveglio ${short(s.night)}`}</small></span>
      <button class="arrow" onClick=${() => move(-1)} disabled=${idx <= 0} aria-label="Sonno dopo" title="Sonno dopo">›</button></div>
    <div class="ring-box">${s.score ? html`<${Ring} value=${s.score} max=${100} label=${n0(s.score)} sub="punteggio" color=${scoreColor(s.score)} />` : html`<${Ring} value=${asleep} max=${480} label=${hmin(asleep)} sub=${s.is_nap ? "pisolino" : "dormito"} />`}
      <div class="big-side">Dormito<b>${hmin(asleep)}</b><span class="muted small">${s.is_nap ? `${clock(s.local_start)} → ${clock(s.local_end)}` : avg30?.nights ? `media 30 notti ${hmin(avg30.duration_min)}` : ""}</span></div></div>
    ${!s.is_nap && asleep > 0 && (s.deep_min || s.rem_min) ? html`<div class="meters">${STAGES.filter((st) => st.k !== "awake").reverse().map((st) => { const p = ((s[`${st.k}_min`] || 0) / asleep) * 100, ok = p >= st.range[0] && p <= st.range[1] + 5;
      return html`<${Meter} label=${st.label} value=${p} max=${60} color=${st.color} cols="70px 1fr auto" text=${html`<b>${n0(p)}%</b> <span style="color:${ok ? "var(--muted)" : "var(--warn)"}">tip. ${st.range[0]}–${st.range[1]}</span>`} />`; })}</div>
      <div class="foot"><span>Percentuali sul tempo dormito; fasce tipiche per un adulto.</span></div>` : ""}</section>`;
}

function StagesPanel({ nights }) {
  const n = range.value, list = nights.slice(-n);
  const sel = list.findIndex((x) => x.session_ids?.includes(selected.value));
  const order = ["deep", "light", "rem", "awake"], st = (k) => STAGES.find((x) => x.k === k);
  return html`<${Panel} title="Fasi per notte" right=${html`<span class="right">ore dormite, per giorno di risveglio</span><${Seg} tiny value=${n} onChange=${(v) => { range.value = v; ls.set("sleepRange", String(v)); }} label="Periodo" options=${[[14, "14"], [30, "30"], [90, "90"]]} />`}>
    <div class="chart-pad"><${Bars} labels=${list.map((x) => short(x.date))} series=${order.map((k) => ({ label: st(k).label, color: st(k).color, values: list.map((x) => (x[`${k}_min`] || 0) / 60) }))}
        height=${200} goal=${8} fmt=${(v) => hmin(v * 60)} tickFmt=${(v) => `${n1(v)} h`} every=${n > 30 ? 10 : n > 14 ? 4 : 2} onPick=${(i) => list[i].session_ids?.length && (selected.value = list[i].session_ids[0])} selected=${sel >= 0 ? sel : null} />
      <div class="legend">${order.map((k) => html`<span><i style="background:${st(k).color}"></i>${st(k).label}</span>`)}<span>· tratteggio 8 h · clic su una notte per aprirla</span></div></div><//>`;
}

// finestra di sonno per notte: barra da quando ti addormenti a quando ti svegli, sull'asse delle ore
function WindowPanel({ nights, avg }) {
  const [ref, W] = useWidth(600);
  const [hov, setHov] = useState(null);
  const n = range.value, list = nights.slice(-n);
  const has = list.filter((x) => x.bedtime && x.wake_time);
  if (!has.length) return null;
  const beds = has.map((x) => axisMin(x.bedtime)), wakes = has.map((x) => { const w = axisMin(x.wake_time); return w; });
  const lo = Math.floor(Math.min(...beds) / 60) * 60, hi = Math.ceil(Math.max(...wakes) / 60) * 60;
  const H = 210, top = 8, base = H - 20, L = 40, y = (m) => top + ((m - lo) / (hi - lo || 1)) * (base - top), w = (W - L) / list.length;
  const hours = []; for (let t = lo; t <= hi; t += Math.max(60, Math.round((hi - lo) / 6 / 60) * 60)) hours.push(t);
  const every = n > 30 ? 10 : n > 14 ? 4 : 2;
  return html`<${Panel} title="Orari di sonno" right=${html`<span class="right">${avg?.bedtime ? `a letto in media ${avg.bedtime} (±${n0(avg.bedtime_spread_min)} min), sveglia ${avg.wake_time}` : ""}</span>`}>
    <div class="chart-pad"><div ref=${ref} class="chart-box"><svg class="bars" viewBox="0 0 ${W} ${H}" style="height:${H}px" role="img" aria-label="Orari di sonno per notte">
      ${hours.map((t) => html`<line x1=${L} x2=${W} y1=${y(t)} y2=${y(t)} stroke="var(--rule-soft)" /><text x="0" y=${y(t) + 3}>${hhmm(t)}</text>`)}
      ${avg?.bedtime && html`<line x1=${L} x2=${W} y1=${y(axisMin(avg.bedtime))} y2=${y(axisMin(avg.bedtime))} stroke="var(--accent)" stroke-dasharray="3 4" opacity=".7" />`}
      ${avg?.wake_time && html`<line x1=${L} x2=${W} y1=${y(axisMin(avg.wake_time))} y2=${y(axisMin(avg.wake_time))} stroke="var(--accent)" stroke-dasharray="3 4" opacity=".7" />`}
      ${list.map((x, i) => { const cx = L + i * w, on = x.session_ids?.includes(selected.value); return html`<g class="hit" onClick=${() => x.session_ids?.length && (selected.value = x.session_ids[0])} onMouseEnter=${() => setHov(i)} onMouseLeave=${() => setHov((h) => (h === i ? null : h))}>
        <rect x=${cx} y=${top} width=${w} height=${base - top} fill=${on ? "var(--accent-soft)" : "transparent"} rx="3" />
        ${x.bedtime && x.wake_time && html`<rect x=${cx + w * 0.22} y=${y(axisMin(x.bedtime))} width=${w * 0.56} height=${Math.max(2, y(axisMin(x.wake_time)) - y(axisMin(x.bedtime)))} rx="3" fill=${on ? "var(--accent)" : "color-mix(in srgb, var(--accent) 55%, var(--rule))"} />`}
        ${i % every === 0 && html`<text x=${cx + w / 2} y=${H - 4} text-anchor="middle">${short(x.date)}</text>`}</g>`; })}
      ${hov != null && list[hov]?.bedtime && html`<${SvgTip} x=${L + hov * w + w / 2} y=${y(axisMin(list[hov].bedtime))} W=${W} lines=${[short(list[hov].date), `${list[hov].bedtime} → ${list[hov].wake_time}`, hmin(list[hov].duration_min)]} />`}
    </svg></div><div class="legend"><span>Tratteggio: orari medi. Barre più allineate = sonno più regolare.</span></div></div><//>`;
}

function AvgPanel({ s, metrics }) {
  const a7 = s.avg_7, a30 = s.avg_30;
  const mAvg = (k, days) => { const pts = (metrics?.[k]?.points || []).filter((p) => p.t > addDays(todayKey(), -days)); return pts.length ? pts.reduce((x, p) => x + p.v, 0) / pts.length : null; };
  const rows = [["Dormito", (a) => hmin(a.duration_min)], ["A letto", (a) => a.bedtime || "–"], ["Sveglia", (a) => a.wake_time || "–"], ["Regolarità", (a) => (a.bedtime_spread_min != null ? `±${n0(a.bedtime_spread_min)} min` : "–")],
    ["Profondo", (a) => hmin(a.deep_min)], ["REM", (a) => hmin(a.rem_min)], ["Punteggio", (a) => n0(a.score)]];
  return html`<${Panel} title="Medie"><table>
    <thead><tr><th></th><th class="n">7 notti</th><th class="n">30 notti</th></tr></thead>
    <tbody>${rows.map(([l, f]) => html`<tr><td>${l}</td><td class="n"><b>${a7.nights ? f(a7) : "–"}</b></td><td class="n muted">${a30.nights ? f(a30) : "–"}</td></tr>`)}
      <tr><td>FC nel sonno</td><td class="n"><b>${n0(mAvg("sleeping_hr", 7))}</b></td><td class="n muted">${n0(mAvg("sleeping_hr", 30))}</td></tr>
      <tr><td>HRV nel sonno</td><td class="n"><b>${n0(mAvg("sleeping_hrv", 7))}</b></td><td class="n muted">${n0(mAvg("sleeping_hrv", 30))}</td></tr></tbody></table>
    <div class="hintline">${a7.nights} notti negli ultimi 7 giorni, ${a30.nights} negli ultimi 30.</div><//>`;
}

function RecoveryPanel({ metrics, list }) {
  const sel = list.find((x) => x.id === selected.value);
  const box = (k, unit, label) => { const m = metrics?.[k]; if (!m?.points.length) return null; const pts = m.points, last = pts[pts.length - 1];
    return html`<div class="pad" style="padding-bottom:4px"><div style="display:flex;justify-content:space-between;font-size:.84rem"><span>${label}</span><span class="mono"><b>${n0(last.v)}</b> ${unit} <span class="muted">· media ${n0(m.stats.avg)}</span></span></div>
      <${Spark} data=${pts.map((p) => ({ key: p.t, v: p.v, label: short(p.t) }))} selected=${sel?.night} onPick=${(t) => { const x = list.find((y) => y.night === t && !y.is_nap); if (x) selected.value = x.id; }} height=${64} min0=${false} unit=" ${unit}" /></div>`; };
  const a = box("sleeping_hr", "bpm", "FC nel sonno"), b = box("sleeping_hrv", "ms", "HRV nel sonno");
  if (!a && !b) return null;
  return html`<${Panel} title="Recupero notturno" right=${html`<span class="right">30 notti</span>`}>${a}${b}<div class="hintline">FC più bassa e HRV più alta della tua media di solito vogliono dire recupero migliore.</div><//>`;
}

function ListPanel({ list }) {
  const { part, pager } = usePage(list, 14);
  return html`<${Panel} title="Tutti i sonni" right=${html`<span class="right">${list.length}</span>`}>
    <div class="scroll"><table class="wide">
      <thead><tr><th>Risveglio</th><th>Orari</th><th class="n">Dormito</th><th class="n">Profondo</th><th class="n">REM</th><th class="n">Efficienza</th><th class="n">Punteggio</th></tr></thead>
      <tbody>${part.map((s) => html`<tr class="hov link ${s.id === selected.value ? "sel" : ""}" key=${s.id} onClick=${() => { selected.value = s.id; scrollTo({ top: 0, behavior: "smooth" }); }}>
        <td>${cap(F.wd.format(dateOf(s.night)))}${s.is_nap && html`<span class="tag acc">pisolino</span>`}${s.source === "manual" && html`<span class="tag est" title="Inserito a mano: orari e durata, senza fasi">stimato</span>`}</td><td class="mono">${clock(s.local_start)} → ${clock(s.local_end)}</td>
        <td class="n">${hmin(s.duration_min)}</td><td class="n">${s.deep_min ? hmin(s.deep_min) : "–"}</td><td class="n">${s.rem_min ? hmin(s.rem_min) : "–"}</td>
        <td class="n">${s.efficiency ? `${n0(s.efficiency)}%` : "–"}</td><td class="n" style="color:${scoreColor(s.score)}">${s.score ? n0(s.score) : "–"}</td></tr>`)}</tbody></table></div>${pager}
    <div class="hintline">Una notte senza orologio? Puoi <${ManualLink} />.</div><//>`;
}

export function Sleep() {
  const n = range.value, t = todayKey(), from = addDays(t, -95);
  const r = useApi([`/api/sleep/summary?days=${Math.max(30, n)}`, "/api/sleep?limit=500"], { keep: true });
  const mr = useApi(["sleeping_hr", "sleeping_hrv", "respiratory_rate"].map((k) => `/api/metrics/${k}?start=${from}&end=${t}`));
  const metrics = mr.data ? { sleeping_hr: mr.data[0], sleeping_hrv: mr.data[1], respiratory_rate: mr.data[2] } : null;
  const recent = metrics ? Object.fromEntries(Object.entries(metrics).map(([k, m]) => [k, { ...m, points: m.points.filter((p) => p.t > addDays(t, -30)) }])) : null;
  if (!r.data) return html`<${PageHead} title="Sonno" />${r.error ? html`<${ErrorBox} error=${r.error} />` : html`<${Loading} />`}`;
  const [s, l] = r.data, list = l.sleep;
  if (!list.length) return html`<${PageHead} title="Sonno" /><div class="panel empty-big">Nessun dato sul sonno. Reimporta l'export di Samsung Health oppure sincronizza l'app HealthSync.<br /><span class="small">Oppure <${ManualLink} />.</span></div><${ManualDialog} />`;
  if (!selected.value || !list.some((x) => x.id === selected.value)) selected.value = (list.find((x) => !x.is_nap) || list[0]).id;
  return html`<${PageHead} title="Sonno" sub="Dati dall'orologio tramite Samsung Health. Il giorno di una notte è quello del risveglio." />
    <div class="cols"><div class="stack"><${NightPanel} id=${selected.value} metrics=${metrics} /><${StagesPanel} nights=${s.nights} /><${WindowPanel} nights=${s.nights} avg=${s.avg_30} /><${ListPanel} list=${list} /></div>
      <aside class="side first"><${NightCard} list=${list} avg30=${s.avg_30} /><${AvgPanel} s=${s} metrics=${recent} /><${RecoveryPanel} metrics=${recent} list=${list} /></aside></div><${ManualDialog} />`;
}
