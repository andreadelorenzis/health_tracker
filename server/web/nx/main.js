// Avvio del frontend nuovo e ponte con quello vecchio.
// Per ogni indirizzo: se la sezione è già migrata (ROUTES) e non è forzata alla versione vecchia dal debug,
// la disegna Preact in #nx-app; altrimenti si accende il frontend vecchio (style.css, topbar e #view) e decide route().
import { html, render, signal, computed, useEffect, ls, isOn, enabled, debugOn, forcedOld, setForcedOld, Icon, Toast, TokenDialog, AskDialog } from "./lib.js";
import { Assistant } from "./assistant.js";

// sezioni migrate: key = nome del toggle di debug, section = colore, load = modulo della pagina
export const ROUTES = [
  { key: "settings", label: "Impostazioni", section: "settings", re: /^\/settings$/, load: () => import("./pages/settings.js"), comp: "Settings" },
  { key: "home", label: "Dashboard", section: "home", re: /^\/(?:home)?$/, load: () => import("./pages/dashboard.js"), comp: "Dashboard" },
  { key: "home", label: "Dashboard", section: "home", re: /^\/load$/, load: () => import("./pages/dashboard.js"), comp: "Load" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym$/, load: () => import("./pages/gym.js"), comp: "Overview" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym\/templates$/, load: () => import("./pages/gym.js"), comp: "Templates" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym\/templates\/(new|\d+)$/, load: () => import("./pages/gym.js"), comp: "TemplateEditor" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym\/exercises$/, load: () => import("./pages/gym.js"), comp: "Exercises" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym\/exercises\/(.+)$/, load: () => import("./pages/gym.js"), comp: "Exercise" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym\/history$/, load: () => import("./pages/gym.js"), comp: "History" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym\/history\/(.+)$/, load: () => import("./pages/gym.js"), comp: "Session" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym\/body$/, load: () => import("./pages/gym.js"), comp: "Body" },
  { key: "gym", label: "Palestra", section: "gym", re: /^\/gym\/session$/, load: () => import("./pages/workout.js"), comp: "Workout" },
  { key: "data", label: "Altri dati", section: "data", re: /^\/data(?:\/(.*))?$/, load: () => import("./pages/data.js"), comp: "Data" },
  { key: "activities", label: "Attività", section: "activities", re: /^\/activities$/, load: () => import("./pages/activities.js"), comp: "Activities" },
  { key: "runs", label: "Corse", section: "runs", re: /^\/runs$/, load: () => import("./pages/runs.js"), comp: "Runs" },
  { key: "runs", label: "Corse", section: "runs", re: /^\/runs\/trends$/, load: () => import("./pages/runs.js"), comp: "Trends" },
  { key: "run", label: "Dettaglio attività", section: () => (sessionStorage.getItem("lastList") === "#/runs" ? "runs" : "activities"), re: /^\/run\/(\d+)$/, load: () => import("./pages/run.js"), comp: "Run" },
  { key: "food", label: "Pasti", section: "food", re: /^\/food$/, load: () => import("./pages/food.js"), comp: "Registro" },
  { key: "food", label: "Pasti", section: "food", re: /^\/food\/saved(?:\/(meals|foods|supplements))?$/, load: () => import("./pages/food_saved.js"), comp: "Saved" },
  { key: "sleep", label: "Sonno", section: "sleep", re: /^\/sleep$/, load: () => import("./pages/sleep.js"), comp: "Sleep" },
  { key: "food", label: "Pasti", section: "food", re: /^\/food\/stats$/, load: () => import("./pages/food_stats.js"), comp: "Stats" },
];

const NAV = [["#/", "home", "Dashboard"], ["#/activities", "activities", "Attività"], ["#/runs", "runs", "Corse"], ["#/gym", "gym", "Palestra"], ["#/sleep", "sleep", "Sonno"], ["#/food", "food", "Pasti"]];
const page = signal(null);          // { Comp, params, query, path, section, key }
const debugCtx = signal(null);      // { key, label, isNew } della pagina aperta, se ha una versione nuova
const globals = signal([Assistant]);   // componenti globali: l'assistente è in ogni pagina nuova
export const addGlobal = (C) => { globals.value = [...globals.value, C]; };

const $ = (id) => document.getElementById(id);
const els = { cssOld: $("css-legacy"), cssNew: $("css-nx"), oldTop: $("legacy-top"), oldView: $("view"), app: $("nx-app") };
let legacyActive = false, legacyMounted = false, seq = 0;

function legacyOn() {
  els.cssOld.disabled = false; els.cssNew.disabled = true;
  els.oldTop.hidden = false; els.oldView.hidden = false; els.app.hidden = true;
  delete document.documentElement.dataset.section;
  if (!legacyMounted) { legacyMounted = true; window.legacyApi.mountAiDock(); }
  const dock = $("ai-dock"); if (dock) dock.hidden = false;
  legacyActive = window.nxLegacyActive = true;
}
function legacyOff() {
  if (legacyActive) window.legacyApi.leave();
  els.cssOld.disabled = true; els.cssNew.disabled = false;
  els.oldTop.hidden = true; els.oldView.hidden = true; els.app.hidden = false;
  const dock = $("ai-dock"); if (dock) dock.hidden = true;
  legacyActive = window.nxLegacyActive = false;
}

function match(path) {
  for (const r of ROUTES) { const m = r.re.exec(path); if (m) return { r, m }; }
  return null;
}

// posizione di scorrimento per ogni voce della cronologia: tornando indietro si riparte da dove si era
const scrollPos = {};
let scrollId = null;
addEventListener("scroll", () => { if (scrollId) scrollPos[scrollId] = scrollY; }, { passive: true });
function restoreScroll() {
  let id = history.state?.nx;
  const back = !!id;
  if (!id) { id = `n${Date.now()}${++seq}`; history.replaceState({ nx: id }, ""); }
  scrollId = id;
  const y = back ? scrollPos[id] || 0 : 0;
  scrollTo(0, y);
  if (y) [60, 250, 600, 1200].forEach((ms) => setTimeout(() => { if (scrollId === id && Math.abs(scrollY - y) > 4 && document.body.scrollHeight > y) scrollTo(0, y); }, ms));
}

async function show() {
  const my = ++seq;
  let h = location.hash || "#/";
  if (h === "#/ai") { history.replaceState(null, "", "#/"); h = "#/"; window.nxOpenAssistant?.(); }
  const [path, query = ""] = h.slice(1).split("?");
  const hit = match(path || "/");
  const useNew = !!hit && !forcedOld.value.includes(hit.r.key);
  debugCtx.value = hit ? { key: hit.r.key, label: hit.r.label, isNew: useNew } : null;
  if (!useNew) { page.value = null; legacyOn(); await window.legacyApi.route(); return; }
  let mod;
  try { mod = await hit.r.load(); } catch (e) { console.error(e); legacyOn(); await window.legacyApi.route(); return; }
  if (my !== seq) return;
  legacyOff();
  const section = typeof hit.r.section === "function" ? hit.r.section(hit.m) : hit.r.section;
  document.documentElement.dataset.section = section;
  page.value = { Comp: mod[hit.r.comp], params: hit.m, query: new URLSearchParams(query), path, section, key: hit.r.key };
  restoreScroll();
}

function Topbar() {
  const p = page.value;
  enabled.value;
  return html`<header class="topbar"><a class="brand" href="#/">Health Tracker</a>
    <div class="nav" role="navigation">${NAV.filter(([, k]) => isOn(k)).map(([href, k, label]) => html`<a href=${href} class=${p?.section === k ? "on" : ""}>${label}</a>`)}</div>
    <a class="gear ${p?.section === "settings" || p?.section === "data" ? "on" : ""}" href="#/settings" title="Impostazioni" aria-label="Impostazioni"><${Icon} name="gear" size=${19} /></a></header>`;
}

function App() {
  const p = page.value;
  return html`<${Topbar} /><main class="shell">${p && html`<${p.Comp} params=${p.params} query=${p.query} path=${p.path} key=${p.path} />`}</main>
    ${globals.value.map((G) => html`<${G} />`)}<${Toast} /><${TokenDialog} /><${AskDialog} />`;
}

// badge di debug: stili in linea perché deve funzionare anche sulle pagine vecchie (con il loro foglio di stile)
function DebugBadge() {
  const c = debugCtx.value;
  if (!debugOn.value || !c) return null;
  const st = "position:fixed;left:12px;bottom:calc(12px + env(safe-area-inset-bottom,0px));z-index:9999;display:flex;align-items:center;gap:8px;padding:6px 8px 6px 12px;border-radius:999px;background:#151a21;color:#fff;font:500 12px/1.2 system-ui,sans-serif;box-shadow:0 6px 20px rgba(0,0,0,.25)";
  const b = (on) => `border:0;border-radius:999px;padding:4px 10px;cursor:pointer;font:600 12px system-ui,sans-serif;${on ? "background:#fff;color:#151a21" : "background:transparent;color:#cfd6df"}`;
  return html`<div style=${st} role="group" aria-label="Versione della pagina"><span>${c.label}:</span>
    <button style=${b(c.isNew)} onClick=${() => setForcedOld(c.key, false)}>nuova</button>
    <button style=${b(!c.isNew)} onClick=${() => setForcedOld(c.key, true)}>vecchia</button></div>`;
}

render(html`<${App} />`, els.app);
render(html`<${DebugBadge} />`, $("nx-debug"));
addEventListener("hashchange", show);
// cambiando la scelta del debug la pagina si ridisegna subito, sullo stesso indirizzo
let firstRun = true;
computed(() => forcedOld.value.join(",")).subscribe(() => { if (firstRun) { firstRun = false; return; } show(); });
show();
