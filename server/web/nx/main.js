// Avvio della dashboard: per ogni indirizzo trova la pagina in ROUTES e la disegna con Preact in #nx-app.
import { html, render, signal, isOn, enabled, Icon, Toast, TokenDialog, AskDialog } from "./lib.js";
import { Assistant } from "./assistant.js";

// pagine: key = sezione logica, section = colore e voce del menu, load = modulo della pagina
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
const globals = signal([Assistant]);   // componenti globali: l'assistente è in ogni pagina nuova
export const addGlobal = (C) => { globals.value = [...globals.value, C]; };

let seq = 0;

const NotFound = () => html`<div class="empty" style="padding:48px 16px">Pagina non trovata. <a href="#/">Torna alla Dashboard</a></div>`;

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
  if (!hit) {
    delete document.documentElement.dataset.section;
    page.value = { Comp: NotFound, params: null, query: new URLSearchParams(query), path, section: null, key: null };
    restoreScroll();
    return;
  }
  const mod = await hit.r.load();
  if (my !== seq) return;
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

render(html`<${App} />`, document.getElementById("nx-app"));
addEventListener("hashchange", show);
show();
