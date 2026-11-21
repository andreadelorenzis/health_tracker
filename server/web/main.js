"use strict";
// Avvio del frontend vecchio: questo file va caricato per ultimo, quando tutte le sezioni si sono registrate.
// Le pagine le sceglie il ponte del frontend nuovo (nx/main.js): qui si espongono solo le funzioni che gli servono.
window.legacyApi = {
  route: () => route(),
  // lascia il frontend vecchio: annulla i caricamenti in corso, distrugge grafici e mappa, svuota la pagina
  leave() { routeSeq++; cleanup(); $view.innerHTML = ""; },
  mountAiDock() { mountAiDock(); checkProposals(); },
};
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (window.nxLegacyActive) route(); });
