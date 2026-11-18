"use strict";
// Report settimanali scritti dall'assistente: una card riusabile per il coach (Dashboard) e per
// l'alimentazione (Pasti → Analisi e Dashboard). Cambiano solo endpoint e titolo.

const coachRange = (r) => `${F.dayMonth.format(kDate(r.week_start))} – ${F.dayMonthYear.format(kDate(r.week_end))}`;

async function mountCoachCard($el, { compact = false, base = "/api/coach", title = "Report del coach" } = {}) {
  let reports = [], current = null;

  const render = (busy = false, error = "") => {
    const r = current;
    $el.innerHTML = `
      <div class="card-head">
        <h2>${esc(title)}</h2>
        <div class="coach-tools">
          ${reports.length > 1 ? `<select class="field" data-week aria-label="Settimana">${reports.map((x) =>
            `<option value="${x.week_start}"${r && x.week_start === r.week_start ? " selected" : ""}>${coachRange(x)}</option>`).join("")}</select>` : ""}
          <button class="btn small" data-generate ${busy ? "disabled" : ""}>${busy ? "Scrivo…" : r ? "Rigenera" : "Genera"}</button>
        </div>
      </div>
      ${error ? `<p class="err">${esc(error)}</p>` : ""}
      ${r ? `<p class="muted coach-week">Settimana ${coachRange(r)}</p>
             <div class="coach-body${compact ? " compact" : ""}">${md(r.content)}</div>`
          : `<p class="muted">${busy ? "Leggo i dati della settimana scorsa…" : "Ancora nessun report. Ne viene scritto uno da solo ogni lunedì mattina; puoi anche generarlo adesso."}</p>`}`;
    $el.querySelector("[data-week]")?.addEventListener("change", (e) => {
      current = reports.find((x) => x.week_start === e.target.value) || current;
      render();
    });
    $el.querySelector("[data-generate]").addEventListener("click", generate);
  };

  async function generate() {
    render(true);
    try {
      const q = current ? `?week_start=${current.week_start}` : "";
      const r = await (await authFetch(`${base}/reports/generate${q}`, { method: "POST" })).json();
      reports = [r, ...reports.filter((x) => x.week_start !== r.week_start)].sort((a, b) => b.week_start.localeCompare(a.week_start));
      current = r;
      render();
    } catch (e) { render(false, e.message); }
  }

  try {
    reports = (await (await fetch(`${base}/reports`)).json()).reports || [];
    current = reports[0] || null;
    render();
  } catch (e) {
    $el.innerHTML = `<h2>${esc(title)}</h2><p class="muted">${esc(e.message)}</p>`;
  }
}

const mountNutritionReport = ($el, opts = {}) => mountCoachCard($el, { base: "/api/nutrition", title: "Report dell'alimentazione", ...opts });
