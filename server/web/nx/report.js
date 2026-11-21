// Report settimanali scritti dall'assistente (coach e alimentazione): stessa card, cambiano endpoint e titolo.
import { html, useState, useEffect, getJson, authFetch, F, dateOf, fail, Panel } from "./lib.js";

// markdown minimo e sicuro (niente innerHTML): titoli, elenchi, grassetto, codice, paragrafi
export function Md({ text }) {
  const inline = (s) => s.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((p) => (p.startsWith("**") ? html`<b>${p.slice(2, -2)}</b>` : p.startsWith("`") ? html`<code>${p.slice(1, -1)}</code>` : p));
  const out = [];
  let list = null;
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trimEnd();
    const li = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(line);
    if (li) { (list ||= []).push(html`<li>${inline(li[1])}</li>`); continue; }
    if (list) { out.push(html`<ul>${list}</ul>`); list = null; }
    const hd = /^#{1,4}\s+(.*)$/.exec(line);
    if (hd) out.push(html`<h4>${inline(hd[1])}</h4>`);
    else if (line.trim()) out.push(html`<p>${inline(line)}</p>`);
  }
  if (list) out.push(html`<ul>${list}</ul>`);
  return html`<div class="md">${out}</div>`;
}

const range = (r) => `${F.short.format(dateOf(r.week_start))} – ${F.shortY.format(dateOf(r.week_end))}`;

export function Report({ base = "/api/coach", title = "Report del coach", compact = false }) {
  const [reports, setReports] = useState(null), [cur, setCur] = useState(null), [busy, setBusy] = useState(false), [error, setError] = useState("");
  useEffect(() => { getJson(`${base}/reports`).then((d) => { const l = d.reports || []; setReports(l); setCur(l[0] || null); }).catch((e) => setError(e.message)); }, [base]);
  const generate = async () => {
    setBusy(true); setError("");
    try {
      const q = cur ? `?week_start=${cur.week_start}` : "";
      const r = await (await authFetch(`${base}/reports/generate${q}`, { method: "POST" })).json();
      const l = [r, ...(reports || []).filter((x) => x.week_start !== r.week_start)].sort((a, b) => b.week_start.localeCompare(a.week_start));
      setReports(l); setCur(r);
    } catch (e) { setError(e.message); fail("Report non generato", e); } finally { setBusy(false); }
  };
  const right = html`<span style="margin-left:auto;display:flex;gap:6px;align-items:center;flex-wrap:wrap">
    ${reports?.length > 1 && html`<select class="field" value=${cur?.week_start} onChange=${(e) => setCur(reports.find((x) => x.week_start === e.target.value))} aria-label="Settimana">${reports.map((x) => html`<option value=${x.week_start}>${range(x)}</option>`)}</select>`}
    <button class="btn sm" disabled=${busy} onClick=${generate}>${busy ? "Scrivo…" : cur ? "Rigenera" : "Genera"}</button></span>`;
  return html`<${Panel} title=${title} right=${right}><div class="report ${compact ? "compact" : ""}">
    ${error && html`<p class="note" style="color:var(--danger)">${error}</p>`}
    ${cur ? html`<p class="muted small">Settimana ${range(cur)}</p><${Md} text=${cur.content} />`
      : html`<p class="muted">${busy ? "Leggo i dati della settimana scorsa…" : reports ? "Ancora nessun report. Ne viene scritto uno da solo ogni lunedì mattina; puoi anche generarlo adesso." : "Caricamento…"}</p>`}</div><//>`;
}
