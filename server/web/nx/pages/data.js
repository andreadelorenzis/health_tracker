// Altri dati (fuori dal menu, si apre dalle Impostazioni): metriche di Samsung Health e dataset grezzi.
import { html, signal, useState, ls, todayKey, addDays, dateOf, cap, n0, short, F, useApi, go, PageHead, Panel, Seg, Bars, Line, Kv, Wait, usePage } from "../lib.js";

const range = signal(ls.get("dataRange", "30"));
const hourly = signal(ls.get("dataHourly", "") === "1");
const fmtV = (m, v) => (v == null ? "–" : Number(v).toLocaleString("it-IT", { maximumFractionDigits: m.decimals ?? 1, minimumFractionDigits: 0 }));
const dayLabel = (t) => (t ? short(t.slice(0, 10)) : "–");
const short_ds = (d) => d.replace(/^com\.samsung\.s?health\./, "");

function Mini({ metric }) {
  const t = todayKey(), r = useApi(`/api/metrics/${encodeURIComponent(metric)}?start=${addDays(t, -29)}&end=${t}`);
  const pts = r.data?.points || [];
  if (pts.length < 2) return html`<span class="muted small">–</span>`;
  const W = 90, H = 24, vs = pts.map((p) => p.v), lo = Math.min(...vs), hi = Math.max(...vs);
  const line = pts.map((p, i) => `${(i / (pts.length - 1)) * W},${H - 2 - ((p.v - lo) / (hi - lo || 1)) * (H - 4)}`).join(" ");
  return html`<svg width=${W} height=${H} viewBox="0 0 ${W} ${H}" aria-hidden="true"><polyline points=${line} fill="none" stroke="var(--accent)" stroke-width="1.3" /></svg>`;
}

function Overview() {
  const r = useApi(["/api/metrics", "/api/raw"]);
  return html`<a class="back" href="#/settings">← Impostazioni</a>
    <${PageHead} title="Altri dati" sub="Tutto quello che arriva da Samsung Health oltre ad allenamenti e sonno. Clic su una metrica per il grafico e i valori." />
    <${Wait} r=${r}>${([{ metrics }, { datasets }]) => {
      if (!metrics.length && !datasets.length) return html`<div class="panel empty-big">Ancora nessun dato. Reimporta l'export di Samsung Health.</div>`;
      const cats = [...new Set(metrics.map((m) => m.category))];
      return html`<div class="masonry">${cats.map((c) => { const list = metrics.filter((m) => m.category === c); return html`<${Panel} title=${c} right=${html`<span class="right">${list.length} metriche</span>`}>
        <table><thead><tr><th>Metrica</th><th class="n">Ultimo</th><th>30 giorni</th></tr></thead><tbody>
          ${list.map((m) => html`<tr class="hov link" onClick=${() => go(`#/data/${encodeURIComponent(m.metric)}`)}>
            <td class="name">${m.label}<span class="sub">${dayLabel(m.last)} · ${m.count.toLocaleString("it-IT")} valori</span></td>
            <td class="n"><b>${fmtV(m, m.last_value)}</b> <span class="muted">${m.unit}</span></td><td><${Mini} metric=${m.metric} /></td></tr>`)}
        </tbody></table><//>`; })}</div>
        <${Panel} title="Dati grezzi" right=${html`<a class="btn sm" style="margin-left:auto" href="#/data/raw">Apri</a>`}><div class="pad">
          <b>${datasets.length} dataset di Samsung Health</b> <span class="muted">· ${datasets.reduce((a, d) => a + d.count, 0).toLocaleString("it-IT")} righe conservate con tutte le colonne originali, per analisi future e per l'assistente.</span></div><//>`; }}<//>`;
}

function Metric({ metric }) {
  const rg = range.value, t = todayKey(), start = rg === "all" ? "2000-01-01" : addDays(t, -(Number(rg) - 1));
  const r0 = useApi(`/api/metrics/${encodeURIComponent(metric)}?start=${start}&end=${t}`, { keep: true });
  const canHour = r0.data && !r0.data.daily && Number(rg) <= 7;
  const rh = useApi(canHour && hourly.value ? `/api/metrics/${encodeURIComponent(metric)}?start=${start}&end=${t}&aggregate=hour` : null);
  const r = canHour && hourly.value && rh.data ? rh : r0;
  return html`<a class="back" href="#/data">← Altri dati</a><${Wait} r=${r}>${(d) => {
    const pts = d.points, st = d.stats, sum = d.fn === "sum";
    const label = (p) => (p.t.length > 10 ? `${dayLabel(p.t)} ${p.t.slice(11, 16)}` : dayLabel(p.t));
    const band = !sum && pts.length && pts[0].n != null && !d.daily && pts.some((p) => p.max !== p.min);
    return html`<${PageHead} title=${d.label} sub="${d.category}${d.unit ? ` · ${d.unit}` : ""} · ${d.aggregate === "day" ? (sum ? "totale per giorno" : d.fn === "last" ? "valore del giorno" : "media per giorno") : d.aggregate === "hour" ? "media per ora" : "valori originali"}" />
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><${Seg} value=${rg} onChange=${(v) => { range.value = v; ls.set("dataRange", v); }} label="Periodo" options=${[["7", "7 g"], ["30", "30 g"], ["90", "90 g"], ["365", "1 anno"], ["all", "Tutto"]]} />
        ${canHour && html`<label class="chip" style="cursor:pointer"><input type="checkbox" checked=${hourly.value} onChange=${(e) => { hourly.value = e.target.checked; ls.set("dataHourly", e.target.checked ? "1" : null); }} style="margin:0 4px 0 0;vertical-align:-1px" />per ora</label>`}</div>
      ${!pts.length ? html`<div class="panel empty-big">Nessun valore in questo periodo. Prova un intervallo più lungo.</div>` : html`
        <${Kv} wide items=${[["Ultimo", `${fmtV(d, st.last)} ${d.unit}`], [sum ? "Media al giorno" : "Media", `${fmtV(d, st.avg)} ${d.unit}`], ["Minimo", `${fmtV(d, st.min)} ${d.unit}`], ["Massimo", `${fmtV(d, st.max)} ${d.unit}`]]} />
        <${Panel} title="Andamento"><div class="chart-pad">${sum
          ? html`<${Bars} labels=${pts.map(label)} series=${[{ label: d.label, color: "var(--accent)", values: pts.map((p) => p.v) }]} height=${230} goal=${st.avg} fmt=${(v) => fmtV(d, v)} unit=" ${d.unit}" every=${Math.max(1, Math.ceil(pts.length / 8))} highlightLast />`
          : html`<${Line} series=${[{ points: pts.map((p, i) => [i, p.v]), color: "var(--accent)" }, ...(band ? [{ points: pts.map((p, i) => [i, p.max]), color: "color-mix(in srgb, var(--accent) 30%, transparent)" }, { points: pts.map((p, i) => [i, p.min]), color: "color-mix(in srgb, var(--accent) 30%, transparent)" }] : [])]}
              height=${230} xFmt=${(i) => (pts[Math.round(i)] ? label(pts[Math.round(i)]) : "")} yFmt=${(v) => fmtV(d, v)} unit=" ${d.unit}" />`}
          ${band && html`<div class="legend"><span>Linee chiare: minimo e massimo del periodo.</span></div>`}</div><//>
        <${Values} pts=${pts} d=${d} label=${label} />`}`; }}<//>`;
}
function Values({ pts, d, label }) {
  const rows = [...pts].reverse(), { part, pager } = usePage(rows, 30);
  const detail = pts[0].n != null && !d.daily;
  return html`<${Panel} title="Valori" right=${html`<span class="right">${pts.length}</span>`}><div class="scroll"><table>
    <thead><tr><th>Quando</th><th class="n">${d.fn === "sum" ? "Totale" : "Valore"}</th>${detail && html`<th class="n">Min</th><th class="n">Max</th><th class="n">Misure</th>`}</tr></thead>
    <tbody>${part.map((p) => html`<tr><td>${label(p)}</td><td class="n"><b>${fmtV(d, p.v)}</b></td>${detail && html`<td class="n muted">${fmtV(d, p.min)}</td><td class="n muted">${fmtV(d, p.max)}</td><td class="n muted">${p.n}</td>`}</tr>`)}</tbody></table></div>${pager}<//>`;
}

function RawList() {
  const r = useApi("/api/raw");
  return html`<a class="back" href="#/data">← Altri dati</a>
    <${PageHead} title="Dati grezzi" sub="Le righe dei file di Samsung Health, conservate con tutte le colonne originali. Servono per analisi future e all'assistente, che le può interrogare." />
    <${Wait} r=${r}>${({ datasets }) => html`<${Panel} title="Dataset" right=${html`<span class="right">${datasets.length}</span>`}><div class="scroll"><table>
      <thead><tr><th>Dataset</th><th class="n">Righe</th><th>Dal</th><th>Al</th></tr></thead>
      <tbody>${datasets.map((d) => html`<tr class="hov link" onClick=${() => go(`#/data/raw/${encodeURIComponent(d.dataset)}`)}><td class="mono">${short_ds(d.dataset)}</td><td class="n">${d.count.toLocaleString("it-IT")}</td><td class="muted">${d.first ? F.shortY.format(dateOf(d.first)) : "–"}</td><td class="muted">${d.last ? F.shortY.format(dateOf(d.last)) : "–"}</td></tr>`)}</tbody>
    </table></div><//>`}<//>`;
}

const TECH = /^(create_sh_ver|modify_sh_ver|deviceuuid|pkg_name|datauuid|update_time|create_time|time_offset|client_data)/;
function RawDataset({ dataset }) {
  const [page, setPage] = useState(0), SIZE = 50;
  const r = useApi(`/api/raw/${encodeURIComponent(dataset)}?limit=${SIZE}&offset=${page * SIZE}`, { keep: true });
  return html`<a class="back" href="#/data/raw">← Dati grezzi</a><${Wait} r=${r}>${(d) => {
    const counts = new Map();
    for (const row of d.rows) for (const k of Object.keys(row)) if (row[k] != null) counts.set(k, (counts.get(k) || 0) + 1);
    // le colonne più piene per prime, quelle tecniche in fondo
    const cols = [...counts.keys()].sort((a, b) => TECH.test(a) - TECH.test(b) || (a === "start_time" ? -1 : b === "start_time" ? 1 : 0));
    const pages = Math.ceil(d.total / SIZE);
    return html`<${PageHead} title=${short_ds(dataset)} sub="${d.total.toLocaleString("it-IT")} righe · ${cols.length} colonne · le più recenti prima" />
      <${Panel} title="Righe" right=${html`<span class="right mono">pagina ${page + 1} di ${n0(pages)}</span>`}><div class="scroll"><table class="raw">
        <thead><tr>${cols.map((c) => html`<th>${c}</th>`)}</tr></thead>
        <tbody>${d.rows.map((row) => html`<tr>${cols.map((c) => html`<td class="mono" title=${row[c] ?? ""}>${String(row[c] ?? "").slice(0, 40)}</td>`)}</tr>`)}</tbody></table></div>
        ${pages > 1 && html`<div class="hintline pager"><button class="btn sm" disabled=${page === 0} onClick=${() => setPage(page - 1)}>‹ Più recenti</button>
          <span class="mono">${page * SIZE + 1}–${Math.min(d.total, page * SIZE + SIZE)} di ${d.total.toLocaleString("it-IT")}</span>
          <button class="btn sm" disabled=${page >= pages - 1} onClick=${() => setPage(page + 1)}>Meno recenti ›</button></div>`}<//>`; }}<//>`;
}

export function Data({ params }) {
  const parts = (params[1] || "").split("/").filter(Boolean).map(decodeURIComponent);
  if (parts[0] === "raw") return parts[1] ? html`<${RawDataset} dataset=${parts[1]} />` : html`<${RawList} />`;
  return parts[0] ? html`<${Metric} metric=${parts[0]} />` : html`<${Overview} />`;
}
