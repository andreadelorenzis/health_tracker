"use strict";
// ---------- proposte di modifica arrivate dall'MCP (es. da Claude Desktop) ----------
// Al caricamento della pagina, se ci sono proposte in attesa compare un popup con un tab per proposta e i pulsanti
// Approva / Rifiuta. Dopo ogni decisione si passa da soli al tab successivo. Chiuso il popup, le proposte rimaste
// ricompaiono al prossimo caricamento. Solo la dashboard può decidere: l'MCP non ha un tool per approvare.

async function checkProposals() {
  const cfg = await appConfig();
  if (cfg.token_required !== false && !getToken()) return;          // non chiedere il token all'apertura
  let list = [];
  try { list = (await (await authFetch("/api/agent/proposals")).json()).proposals; } catch (_) { return; }
  if (list.length) showProposals(list);
}

function proposalDetailsHtml(details) {
  if (!details.length) return "";
  return `<ul>${details.map((d) => d && typeof d === "object"
    ? `<li><b>${esc(d.label)}:</b><ul>${(d.items || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></li>`
    : `<li>${esc(d)}</li>`).join("")}</ul>`;
}

function showProposals(list) {
  const items = list.map((p) => ({ ...p, outcome: null }));          // outcome: approved | rejected | failed
  let cur = 0, busy = false, decided = 0;
  const box = document.createElement("div");
  box.className = "modal-bg";
  document.body.appendChild(box);
  const close = () => { box.remove(); if (decided) refreshView(); };

  const render = () => {
    const p = items[cur];
    const left = items.filter((x) => !x.outcome).length;
    const when = new Date(p.created_at);
    box.innerHTML = `<div class="card modal proposals" role="dialog" aria-label="Proposte di modifica">
      <div class="proposals-head"><b>Proposte di modifica (${left} in attesa)</b>
        <button class="btn ghost small" data-close title="Chiudi: le proposte restano in attesa">✕</button></div>
      <p class="muted">Arrivate da un client MCP (es. Claude Desktop). Non è cambiato niente finché non approvi.</p>
      <div class="proposal-tabs" role="tablist">${items.map((x, i) => `<button role="tab" data-tab="${i}" aria-pressed="${i === cur}"
        class="${x.outcome || ""}" title="${esc(x.title)}">${x.outcome === "approved" ? "✓" : x.outcome === "rejected" ? "✕" : x.outcome === "failed" ? "⚠" : i + 1}</button>`).join("")}</div>
      <div class="action-card ${p.outcome || "pending"}">
        <div class="action-head"><b>✏️ ${esc(p.title)}</b><span class="tag">${{ approved: "approvata", rejected: "rifiutata", failed: "non riuscita" }[p.outcome] || "in attesa"}</span></div>
        ${proposalDetailsHtml(p.details)}
        ${p.error ? `<p class="err">${esc(p.error)}</p>` : ""}
        <p class="muted proposal-when">Proposta del ${dateFmt.format(when)} alle ${timeFmt.format(when)} · ${esc(p.tool)}</p>
      </div>
      <div class="actions">${p.outcome ? `<button class="btn" data-close>Chiudi</button>` : `
        <button class="btn" data-decide="0"${busy ? " disabled" : ""}>Rifiuta</button>
        <button class="btn primary" data-decide="1"${busy ? " disabled" : ""}>${busy ? "Applico…" : "Approva"}</button>`}</div>
    </div>`;
    box.querySelectorAll("[data-close]").forEach((b) => b.onclick = close);
    box.querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => { cur = Number(b.dataset.tab); render(); });
    box.querySelectorAll("[data-decide]").forEach((b) => b.onclick = () => decide(b.dataset.decide === "1"));
  };

  async function decide(approve) {
    const p = items[cur];
    busy = true; render();
    try {
      const a = await (await postJson(`/api/agent/proposals/${p.id}`, { approve })).json();
      p.outcome = a.status === "approved" ? "approved" : a.status === "failed" ? "failed" : "rejected";
      p.error = a.error;
      decided++;
      if (p.outcome === "failed") toast(`Non riuscita: ${a.error || "errore"}`, false);
    } catch (e) {
      p.outcome = "failed"; p.error = e.message;
    }
    busy = false;
    const next = items.findIndex((x, i) => i > cur && !x.outcome);
    const any = next >= 0 ? next : items.findIndex((x) => !x.outcome);
    if (any < 0) {
      const ok = items.filter((x) => x.outcome === "approved").length;
      close();
      toast(`✓ Proposte decise: ${ok} approvate, ${items.length - ok} no. Le modifiche approvate si possono annullare dal registro dell'assistente.`);
      return;
    }
    if (p.outcome !== "failed") cur = any;                          // se è fallita resta lì, così si vede l'errore
    render();
  }

  render();
}
