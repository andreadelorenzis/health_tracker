"use strict";
// ---------- impostazioni (ingranaggio nella barra in alto) ----------

async function viewSettings() {
  $view.innerHTML = `
    <h1>Impostazioni</h1>
    <div class="card section" id="backups"><p class="muted">Caricamento…</p></div>
    <div class="card section" id="food-groups"><p class="muted">Caricamento…</p></div>`;
  mountBackups(document.getElementById("backups"));
  mountFoodGroups(document.getElementById("food-groups"));
}

registerView("#/settings", "settings", () => viewSettings());

// ----- gruppi alimentari delle voci dei pasti (per punteggio e analisi) -----
async function mountFoodGroups($el) {
  const d = await (await fetch("/api/food/groups")).json();
  const st = d.status;
  $el.innerHTML = `<div class="card-head"><h2>Gruppi alimentari</h2><button class="btn small" data-run${st.running ? " disabled" : ""}>${st.running ? `In corso… ${st.done}/${st.todo}` : "Classifica adesso"}</button></div>
    <p class="muted" style="margin-top:0">Ogni voce dei pasti ha un gruppo (frutta, verdura, cereali integrali, carne rossa…): servono al punteggio
      dell'alimentazione e alle analisi. L'IA lo assegna analizzando il pasto; le voci vecchie o senza gruppo vengono classificate all'avvio del server, o da qui.</p>
    <p>${d.missing ? `<b>${d.missing}</b> voci senza gruppo.` : "✓ Tutte le voci hanno un gruppo."}${st.error ? ` <span class="err">Ultimo tentativo non riuscito: ${esc(st.error)}</span>` : ""}</p>`;
  $el.querySelector("[data-run]").onclick = async () => {
    try {
      const r = await (await authFetch("/api/food/groups/backfill", { method: "POST" })).json();
      toast(r.started ? "Classificazione avviata" : "Già in corso", r.started);
      setTimeout(() => mountFoodGroups($el), 3000);
    } catch (e) { toast(e.message, false); }
  };
  if (st.running) setTimeout(() => document.body.contains($el) && mountFoodGroups($el), 3000);
}

// ----- backup del database -----
const RESTORE_WORD = "RIPRISTINA";

async function mountBackups($el, fresh = "") {
  let list;
  try { list = await (await authFetch("/api/backups")).json(); }
  catch (e) { $el.innerHTML = `<h2>Backup del database</h2><p class="muted">${esc(e.message)}</p>`; return; }
  const size = (b) => `${(b / 1048576).toFixed(1)} MB`;
  const fmt = (iso) => `${dateFmt.format(new Date(iso))} ${timeFmt.format(new Date(iso))}`;
  const label = (b) => {
    const tag = esc(b.name.replace(/^health-\d{8}-\d{6}-?|\.db$/g, "").replace(/-/g, " "));
    if (!b.restore) return tag;
    return `${tag}<br><small>ripristino del ${esc(fmt(b.restore.restored_at))}${b.restore.restored_from_created
      ? ` · ripristinato il backup del ${esc(fmt(b.restore.restored_from_created))}` : ""}</small>`;
  };
  const when = (b) => (b.created ? `${dateFmt.format(new Date(b.created))} ${timeFmt.format(new Date(b.created))}` : b.name);
  $el.innerHTML = `<div class="card-head"><h2>Backup del database</h2><button class="btn small" data-now>Backup adesso</button></div>
    <p class="muted" style="margin-top:0">Ogni giorno a mezzanotte (o appena il server si riaccende, se era spento) una copia in <code>${esc(list.dir)}</code>: si tengono un backup al giorno per 7 giorni, uno a settimana per 4 settimane e l'ultimo «prima del ripristino».</p>
    ${list.warning ? `<p class="err">⚠️ ${esc(list.warning)}</p>` : ""}
    ${list.backups.length ? `<table class="items"><tbody>${list.backups.map((b) => `<tr${b.name === fresh ? ' class="fresh"' : ""}><td>${esc(when(b))}</td>
      <td class="muted">${label(b)}</td><td>${size(b.size)}</td>
      <td><button class="btn ghost small" data-restore="${esc(b.name)}" data-when="${esc(when(b))}">Ripristina</button></td></tr>`).join("")}</tbody></table>` : `<p class="muted">Ancora nessun backup.</p>`}`;
  $el.querySelector("[data-now]").onclick = async (e) => {
    const $b = e.currentTarget;
    $b.disabled = true;
    $b.textContent = "Backup in corso…";
    try {
      const made = await (await authFetch("/api/backups", { method: "POST" })).json();
      await mountBackups($el, made.name);
      toast(`✓ Backup creato (${size(made.size)})`);
    } catch (err) {
      $b.disabled = false;
      $b.textContent = "Backup adesso";
      toast(`Backup non riuscito: ${err.message}`, false);
    }
  };
  $el.querySelectorAll("[data-restore]").forEach((b) => b.addEventListener("click", async () => {
    const ok = await confirmTyped({
      title: "Ripristinare questo backup?",
      html: `Tutti i dati tornano com'erano il <b>${esc(b.dataset.when)}</b>: quello che è stato registrato dopo sparisce dalla dashboard.
        Prima del ripristino il server salva una copia dello stato attuale, per poter tornare indietro.`,
      word: RESTORE_WORD, ok: "Ripristina",
    });
    if (!ok) return;
    const hide = busyOverlay("Ripristino in corso… non chiudere la pagina");
    let r;
    try {
      r = await (await authFetch(`/api/backups/${encodeURIComponent(b.dataset.restore)}/restore`, { method: "POST" })).json();
    } catch (e) {
      hide();
      alertBox("Ripristino non riuscito", `${e.message}. I dati non sono stati toccati.`);
      return;
    }
    hide();
    await mountBackups($el, r.safety_backup);
    await modal({
      title: "✓ Backup ripristinato",
      html: `I dati sono tornati com'erano il <b>${esc(b.dataset.when)}</b>.<br>
        Lo stato di prima è salvato nel backup evidenziato qui sotto («prima del ripristino»): se hai sbagliato, ripristina quello.`,
      cancel: false,
    });
  }));
}

/** Conferma per le azioni distruttive: il pulsante si sblocca solo scrivendo `word`. */
function confirmTyped({ title, html, word, ok }) {
  return new Promise((resolve) => {
    const box = document.createElement("div");
    box.className = "modal-bg";
    box.innerHTML = `
      <form class="card modal" role="alertdialog" aria-modal="true" aria-labelledby="ct-title">
        <b id="ct-title">${esc(title)}</b>
        <p class="muted">${html}</p>
        <label class="ct-label" for="ct-input">Per confermare scrivi <code>${esc(word)}</code></label>
        <input class="field" id="ct-input" autocomplete="off" autocapitalize="characters" spellcheck="false" aria-describedby="ct-hint">
        <span class="ct-hint" id="ct-hint" aria-live="polite"></span>
        <div class="actions"><button type="button" class="btn">Annulla</button><button class="btn danger" disabled>${esc(ok)}</button></div>
      </form>`;
    const $in = box.querySelector("input"), $ok = box.querySelector(".danger");
    const done = (v) => { box.remove(); document.removeEventListener("keydown", onKey); resolve(v); };
    const onKey = (e) => { if (e.key === "Escape") done(false); };
    const $hint = box.querySelector(".ct-hint");
    $in.addEventListener("input", () => {
      const v = $in.value.trim(), match = v === word;
      $ok.disabled = !match;
      $in.classList.toggle("ok", match);
      $hint.textContent = match ? "✓ Pulsante sbloccato" : v && !word.startsWith(v.toUpperCase()) ? "Il testo non corrisponde" : v && v !== v.toUpperCase() ? "Scrivilo in maiuscolo" : "";
      $hint.className = `ct-hint${match ? " good" : v ? " warn" : ""}`;
    });
    box.querySelector("form").onsubmit = (e) => { e.preventDefault(); if ($in.value.trim() === word) done(true); };
    box.querySelector("button[type=button]").onclick = () => done(false);
    document.addEventListener("keydown", onKey);
    document.body.appendChild(box);
    $in.focus();
  });
}
