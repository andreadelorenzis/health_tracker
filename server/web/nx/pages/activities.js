// Attività: tutte le sessioni (corse, camminate automatiche, palestra…), per periodo e nel calendario.
import { html, signal, computed, useState, ls, ss, todayKey, addDays, addMonths, dateOf, weekStart, cap, n0, n1, short, F, hmS, km, useApi, go,
  PageHead, Panel, Seg, Bars, Meter, Kv, Wait } from "../lib.js";
import { actType } from "../acts.js";

const typeF = signal(ls.get("actType", ""));
const period = signal(ls.get("actPeriod", "day"));
const short_ = signal(ls.get("actShort", "") === "1");
const offset = signal(0), bucketSel = signal(null), daySel = signal(null), calMonth = signal(todayKey().slice(0, 7));
const keyA = (a) => a.local_start.slice(0, 10);

const P = {
  day: { n: 14, label: "Giorni", bucket: (k) => k, step: (k, n) => addDays(k, n), tick: (k) => F.wdDay.format(dateOf(k)), title: (k) => cap(F.full.format(dateOf(k))) },
  week: { n: 12, label: "Settimane", bucket: weekStart, step: (k, n) => addDays(k, 7 * n), tick: short, title: (k) => `${short(k)} – ${F.shortY.format(dateOf(addDays(k, 6)))}` },
  month: { n: 12, label: "Mesi", bucket: (k) => k.slice(0, 7) + "-01", step: addMonths, tick: (k) => F.monthY.format(dateOf(k)), title: (k) => F.monthLong.format(dateOf(k)) },
};
const totals = (list) => ({ dur: list.reduce((s, a) => s + (a.duration_s || 0), 0), dist: list.reduce((s, a) => s + (a.distance_m || 0), 0), kcal: list.reduce((s, a) => s + (a.calories || 0), 0), n: list.length });

function compute(all) {
  const t = typeF.value, list = t ? all.filter((a) => a.exercise_type === t) : all;
  const p = P[period.value], today = todayKey(), last = p.step(p.bucket(today), -offset.value * p.n);
  const buckets = Array.from({ length: p.n }, (_, i) => p.step(last, i - p.n + 1));
  const from = buckets[0], to = p.step(last, 1);
  const inWin = list.filter((a) => keyA(a) >= from && keyA(a) < to);
  const mins = buckets.map((b) => inWin.filter((a) => p.bucket(keyA(a)) === b).reduce((s, a) => s + (a.duration_s || 0), 0) / 60);
  // la media conta i periodi fino a oggi, non quelli prima della prima attività
  const firstKey = all.length ? p.bucket(keyA(all[all.length - 1])) : today;
  const past = buckets.filter((b) => b <= today && b >= firstKey).length || 1;
  let shown, caption;
  if (daySel.value) { shown = list.filter((a) => keyA(a) === daySel.value); caption = P.day.title(daySel.value); }
  else if (bucketSel.value && buckets.includes(bucketSel.value)) { shown = inWin.filter((a) => p.bucket(keyA(a)) === bucketSel.value); caption = p.title(bucketSel.value); }
  else { shown = inWin; caption = `${short(from)} – ${F.shortY.format(dateOf(addDays(to, -1)))}`; }
  return { list, p, buckets, inWin, mins, avg: mins.reduce((a, b) => a + b, 0) / past, max: Math.max(...mins), shown, caption };
}

function TypeChips({ types, total }) {
  const t = typeF.value, set = (v) => { typeF.value = v; ls.set("actType", v); bucketSel.value = null; };
  return html`<div class="chips" style="align-items:center">
    <button class="chip ${t === "" ? "taken" : ""}" onClick=${() => set("")}>Tutte <span class="d">${total}</span></button>
    ${types.map((x) => html`<button class="chip ${t === x.type ? "taken" : ""}" onClick=${() => set(t === x.type ? "" : x.type)}><i class="dot" style="background:${actType(x.type).color}"></i>${actType(x.type).label} <span class="d">${x.count}</span></button>`)}
    <label class="chip" style="cursor:pointer" title="Mostra anche le sessioni sotto 1 minuto (avviate e annullate)"><input type="checkbox" checked=${short_.value} onChange=${(e) => { short_.value = e.target.checked; ls.set("actShort", e.target.checked ? "1" : null); }} style="margin:0 4px 0 0;vertical-align:-1px" />brevi</label></div>`;
}

function TimePanel({ c }) {
  const per = period.value, off = offset.value, si = c.buckets.indexOf(bucketSel.value);
  return html`<${Panel} title="Tempo di allenamento" right=${html`<div style="margin-left:auto;display:flex;gap:6px;align-items:center;flex-wrap:wrap">
      <${Seg} tiny value=${per} onChange=${(v) => { period.value = v; ls.set("actPeriod", v); offset.value = 0; bucketSel.value = null; }} options=${Object.entries(P).map(([k, p]) => [k, p.label.toLowerCase()])} />
      <button class="arrow" onClick=${() => { offset.value = off + 1; bucketSel.value = null; }} aria-label="Periodo precedente">‹</button>
      <button class="arrow" disabled=${off === 0} onClick=${() => { offset.value = off - 1; bucketSel.value = null; }} aria-label="Periodo successivo">›</button></div>`}>
    <div class="chart-pad"><${Bars} labels=${c.buckets.map(c.p.tick)} series=${[{ label: "minuti", color: "var(--accent)", values: c.mins }]} height=${190} goal=${c.avg || null}
        fmt=${(v) => hmS(v * 60)} tickFmt=${(v) => (v >= 60 ? `${n1(v / 60)} h` : `${n0(v)} min`)} every=${per === "day" ? 2 : 1}
        colors=${c.mins.map((v, i) => (bucketSel.value && c.buckets[i] !== bucketSel.value ? "color-mix(in srgb, var(--accent) 30%, var(--rule))" : v === c.max && v > 0 ? "var(--accent)" : "color-mix(in srgb, var(--accent) 70%, var(--rule))"))}
        onPick=${(i) => { daySel.value = null; bucketSel.value = c.buckets[i] === bucketSel.value ? null : c.buckets[i]; }} selected=${si >= 0 ? si : null} />
      <div class="legend"><span>max <b class="mono">${hmS(c.max * 60)}</b></span><span>media <b class="mono">${hmS(c.avg * 60)}</b> (tratteggio)</span><span>clic su una barra per filtrare</span></div></div><//>`;
}

function ActRow({ a, from }) {
  const t = actType(a.exercise_type);
  const bits = [hmS(a.duration_s), a.distance_m ? `${km(a.distance_m)} km` : "", a.calories ? `${n0(a.calories)} kcal` : ""].filter(Boolean);
  return html`<button class="act" onClick=${() => { ss.set("lastList", "#/activities"); go(`#/run/${a.id}`); }}>
    <i class="dot big" style="background:${t.color}"></i>
    <span class="main"><b>${a.title || t.label}</b>${a.auto_detected && html`<span class="tag">automatica</span>`}${a.exercise_type === "treadmill" && html`<span class="tag">tapis roulant</span>`}<span class="muted mono small"> ${a.local_start.slice(11, 16)}</span></span>
    <span class="bits mono">${bits.join(" · ")}</span></button>`;
}
const FIRST = 12, PER = 20;
function ListPanel({ list, caption }) {
  const [all, setAll] = useState(false), [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(list.length / PER)), pg = Math.min(page, pages - 1);
  const part = all ? list.slice(pg * PER, pg * PER + PER) : list.slice(0, FIRST);
  const days = new Map();
  for (const a of part) (days.get(keyA(a)) || days.set(keyA(a), []).get(keyA(a))).push(a);
  return html`<${Panel} title=${html`Attività · <small>${caption}</small>`} right=${html`<span class="right">${list.length}</span>${(bucketSel.value || daySel.value) && html`<button class="btn sm" onClick=${() => { bucketSel.value = null; daySel.value = null; }}>Tutto il periodo</button>`}`}>
    ${part.length ? [...days].map(([k, items]) => html`<div class="act-day"><div class="act-day-h"><b>${P.day.title(k)}</b><span class="muted mono">${hmS(totals(items).dur)}</span></div>
      ${items.map((a) => html`<${ActRow} a=${a} key=${a.id} />`)}</div>`) : html`<div class="empty">Nessuna attività in questo periodo.</div>`}
    ${!all && list.length > FIRST && html`<div class="hintline" style="text-align:center"><button class="btn sm" onClick=${() => { setAll(true); setPage(0); }}>Mostra tutte (${list.length})</button></div>`}
    ${all && pages > 1 && html`<div class="hintline pager"><button class="btn sm" disabled=${pg === 0} onClick=${() => setPage(pg - 1)}>‹ Più recenti</button>
      <span class="mono">${pg * PER + 1}–${Math.min(list.length, pg * PER + PER)} di ${list.length}</span><button class="btn sm" disabled=${pg >= pages - 1} onClick=${() => setPage(pg + 1)}>Meno recenti ›</button></div>`}<//>`;
}

function SummaryPanel({ c }) {
  const t = totals(c.shown);
  return html`<${Panel} title="Riepilogo" right=${html`<span class="right">${c.caption}</span>`}>
    <div class="pad"><div class="big-num mono">${hmS(t.dur)}</div><div class="muted small">di allenamento in ${t.n} ${t.n === 1 ? "sessione" : "sessioni"}</div></div>
    <${Kv} style="margin:0 12px 12px" items=${[["Distanza", `${km(t.dist)} km`], ["Calorie", `${n0(t.kcal)} kcal`], ["Media sessione", t.n ? hmS(t.dur / t.n) : "–"]]} /><//>`;
}
function TypesPanel({ c }) {
  const by = new Map();
  for (const a of c.shown) by.set(a.exercise_type, (by.get(a.exercise_type) || 0) + (a.duration_s || 0));
  const rows = [...by].sort((a, b) => b[1] - a[1]), tot = rows.reduce((s, r) => s + r[1], 0) || 1;
  return html`<${Panel} title="Per tipo">${rows.length ? html`<div class="meters">${rows.map(([k, v]) => html`<${Meter} label=${actType(k).label} value=${v} max=${tot} color=${actType(k).color} cols="110px 1fr auto"
    text=${html`<b>${hmS(v)}</b> ${n0((v / tot) * 100)}%`} />`)}</div>` : html`<div class="empty">–</div>`}<//>`;
}
function CalendarPanel({ list }) {
  const m = calMonth.value, sel = daySel.value, today = todayKey();
  const first = dateOf(`${m}-01`), lead = (first.getDay() + 6) % 7, daysIn = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const cells = [...Array(lead).fill(null), ...Array.from({ length: daysIn }, (_, i) => `${m}-${String(i + 1).padStart(2, "0")}`)];
  const move = (n) => { calMonth.value = addMonths(`${m}-01`, n).slice(0, 7); };
  return html`<${Panel} title="Calendario">
    <div class="daynav"><button class="arrow" onClick=${() => move(-1)} aria-label="Mese prima">‹</button><span class="d">${cap(F.monthLong.format(first))}</span>
      <button class="arrow" disabled=${m >= today.slice(0, 7)} onClick=${() => move(1)} aria-label="Mese dopo">›</button></div>
    <div class="cal-grid">${["L", "M", "M", "G", "V", "S", "D"].map((d) => html`<span class="wd">${d}</span>`)}
      ${cells.map((k) => { if (!k) return html`<span></span>`; const items = list.filter((a) => keyA(a) === k), types = [...new Set(items.map((a) => a.exercise_type))];
        return html`<button class="cday ${k === sel ? "on" : ""} ${k === today ? "today" : ""}" disabled=${k > today} onClick=${() => { daySel.value = k === sel ? null : k; bucketSel.value = null; }}
          title=${items.length ? `${items.length} attività · ${hmS(totals(items).dur)}` : ""}><span>${Number(k.slice(8))}</span><span class="cdots">${types.slice(0, 3).map((t) => html`<i style="background:${actType(t).color}"></i>`)}</span></button>`; })}</div>
    <div class="hintline">Clic su un giorno per vedere solo quel giorno.</div><//>`;
}

export function Activities() {
  const q = short_.value ? "?include_short=true" : "";
  const r = useApi([`/api/activities${q}`, `/api/activities/types${q}`], { keep: true });
  return html`<${Wait} r=${r}>${([acts, types]) => {
    const all = acts.activities;
    if (!all.length) return html`<${PageHead} title="Attività" /><div class="panel empty-big">Nessuna attività. Reimporta l'export di Samsung Health o sincronizza l'app per vedere camminate e allenamenti.</div>`;
    if (typeF.value && !types.types.some((t) => t.type === typeF.value)) typeF.value = "";
    const c = compute(all);
    return html`<${PageHead} title="Attività" sub="Tutte le sessioni dall'orologio: corse, camminate rilevate in automatico, palestra e altri allenamenti." />
      <${TypeChips} types=${types.types} total=${all.length} />
      <div class="cols"><div class="stack"><${TimePanel} c=${c} /><${ListPanel} list=${c.shown} caption=${c.caption} key=${c.caption + typeF.value} /></div>
        <aside class="side"><${SummaryPanel} c=${c} /><${TypesPanel} c=${c} /><${CalendarPanel} list=${c.list} /></aside></div>`; }}<//>`;
}
