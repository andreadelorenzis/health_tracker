"use strict";
// Avvio: questo file va caricato per ultimo, quando tutte le sezioni si sono registrate.
window.addEventListener("hashchange", route);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", route);
mountAiDock();
route();
checkProposals();
