// Dashboard personalizzabile (stessi tipi di card e stesso layout salvato della versione vecchia) e pagina Carico e recupero.
import { html, signal, useState, useEffect, useRef, todayKey, addDays, dateOf, weekStart, cap, n0, n1, short, F, dur, pace, km, hmin, hmS,
  useApi, getJson, authFetch, send, invalidate, notify, fail, ask, go, isOn, enabled, sync,
  PageHead, Panel, Seg, Ring, Meter, Spark, Bars, Line, Kv, Wait, Loading, Dialog, IconBtn, Icon } from "../lib.js";
import { actType, DIST_LABEL } from "../acts.js";
import { MACROS, LABEL, sumVals, meals, catalog, goals, goalsData, supplements, loadFood, logCatalog, mealDay, FoodOverlays } from "./food_common.js";
import { Report } from "../report.js";
import Sortable from "sortablejs";

const MOD = { runs: ["Corse", "var(--a-runs)"], activities: ["Attività", "var(--a-act)"], gym: ["Palestra", "var(--a-gym)"], sleep: ["Sonno", "var(--a-sleep)"], food: ["Pasti", "var(--a-food)"],
  home: ["Recupero", "var(--a-neutral)"], data: ["Altri dati", "var(--a-data)"], ai: ["Assistente", "var(--a-neutral)"] };
const today = () => todayKey();
const Big = ({ v, unit, hint }) => html`<div class="big-num mono">${v}${unit && html`<small> ${unit}</small>`}</div>${hint && html`<div class="muted small">${hint}</div>`}`;
const Empty = ({ text }) => html`<div class="muted small">${text}</div>`;
const scoreColor = (v) => (v == null ? "var(--muted)" : v >= 80 ? "var(--ok)" : v >= 65 ? "var(--warn)" : "var(--danger)");
const ZONE = { basso: ["Carico basso", "var(--z1)"], ottimale: ["Carico ottimale", "var(--ok)"], attenzione: ["Attenzione", "var(--warn)"], rischio: ["Rischio sovraccarico", "var(--danger)"] };
const readyColor = (r) => (r == null ? "var(--muted)" : r >= 70 ? "var(--ok)" : r >= 45 ? "var(--warn)" : "var(--danger)");
const todayFood = () => { const ms = (meals.value || []).filter((m) => mealDay(m) === today()); return { ms, t: sumVals(ms.flatMap((m) => m.items)) }; };

// ---------- tipi di card: mod = modulo (colore e moduli attivabili), body = contenuto ----------
const CARDS = {
  run_week: { mod: "runs", title: "Km questa settimana", link: "#/runs", body() { const r = useApi("/api/stats/summary?period=week&count=16"); if (!r.data) return null;
    const b = r.data.buckets.slice(-8), cur = r.data.current.week, prev = r.data.buckets[r.data.buckets.length - 2];
    return html`<${Big} v=${km(cur.distance_m)} unit="km" hint="${cur.runs} ${cur.runs === 1 ? "corsa" : "corse"}${prev ? ` · scorsa ${km(prev.distance_m)} km` : ""}" />
      <${Bars} labels=${b.map(() => "")} series=${[{ label: "km", color: "var(--a-runs)", values: b.map((x) => x.distance_m / 1000) }]} height=${64} highlightLast fmt=${n1} unit=" km" />`; } },
  run_month: { mod: "runs", title: "Km questo mese", link: "#/runs", body() { const r = useApi("/api/stats/summary?period=week&count=16"); if (!r.data) return null; const c = r.data.current.month;
    return html`<${Big} v=${km(c.distance_m)} unit="km" hint="${c.runs} corse · ${n1(c.duration_s / 3600)} h" />`; } },
  last_run: { mod: "runs", title: "Ultima corsa", body() { const r = useApi("/api/runs?limit=1"); if (!r.data) return null; const x = r.data.runs[0]; if (!x) return html`<${Empty} text="Nessuna corsa" />`;
    return html`<a class="plain" href="#/run/${x.id}" onClick=${() => sessionStorage.setItem("lastList", "#/runs")}><${Big} v=${km(x.distance_m)} unit="km" hint="${cap(F.wd.format(dateOf(x.local_start)))} · ${pace(x.pace_s_per_km)} /km · ${dur(x.duration_s)}" /></a>`; } },
  volume: { mod: "runs", title: "Km per settimana", link: "#/runs", size: "full", body() { const r = useApi("/api/stats/summary?period=week&count=16"); if (!r.data) return null; const b = r.data.buckets;
    return html`<${Bars} labels=${b.map((x) => short(x.period_start))} series=${[{ label: "km", color: "var(--a-runs)", values: b.map((x) => x.distance_m / 1000) }]} height=${170} highlightLast fmt=${n1} unit=" km" every=${2} />`; } },
  records: { mod: "runs", title: "Record personali", link: "#/runs", size: "wide", body() { const r = useApi("/api/stats/records"); if (!r.data) return null;
    return html`<div class="rec-row">${r.data.best_efforts.map((e) => html`<div><span class="muted small">${DIST_LABEL[e.distance_m] || `${e.distance_m} m`}</span><b class="mono">${dur(e.time_s)}</b>${e.estimated ? html`<span class="tag est">stimato</span>` : html`<span class="muted small">${short(e.date)}</span>`}</div>`)}
      ${r.data.longest_run && html`<div><span class="muted small">Più lunga</span><b class="mono">${km(r.data.longest_run.distance_m)} km</b><span class="muted small">${short(r.data.longest_run.local_start)}</span></div>`}</div>`; } },
  last_activity: { mod: "activities", title: "Ultima attività", body() { const r = useApi("/api/activities"); if (!r.data) return null; const a = r.data.activities[0]; if (!a) return html`<${Empty} text="Nessuna attività" />`;
    return html`<a class="plain" href="#/run/${a.id}" onClick=${() => sessionStorage.setItem("lastList", "#/activities")}><${Big} v=${hmS(a.duration_s)} hint="${a.title || actType(a.exercise_type).label} · ${cap(F.wd.format(dateOf(a.local_start)))}${a.distance_m ? ` · ${km(a.distance_m)} km` : ""}" /></a>`; } },
  active_week: { mod: "activities", title: "Allenamento questa settimana", link: "#/activities", body() { const r = useApi("/api/activities"); if (!r.data) return null;
    const w0 = weekStart(today()), list = r.data.activities.filter((a) => a.local_start.slice(0, 10) >= w0), t = list.reduce((s, a) => s + (a.duration_s || 0), 0);
    const types = [...new Set(list.map((a) => a.exercise_type))];
    return html`<${Big} v=${hmS(t)} hint="${list.length} ${list.length === 1 ? "sessione" : "sessioni"}" />
      <div class="chips" style="margin-top:8px">${types.map((k) => html`<span class="chip" style="cursor:default"><i class="dot" style="background:${actType(k).color}"></i>${actType(k).label} <span class="d">${hmS(list.filter((a) => a.exercise_type === k).reduce((s, a) => s + (a.duration_s || 0), 0))}</span></span>`)}</div>`; } },
  gym_last: { mod: "gym", title: "Palestra", link: "#/gym", body() { const r = useApi(["/api/gym/progress?days=30", "/api/gym/sessions?limit=1", "/api/gym/templates"]); if (!r.data) return null;
    const [p, ss, tp] = r.data, a = p.active, s = ss.sessions[0];
    if (a) return html`<a class="plain" href="#/gym/session"><${Big} v="In corso" hint="${a.name} · ${a.sets_done}/${a.sets_total} serie · tocca per continuare" /></a>`;
    return html`${s ? html`<a class="plain" href="#/gym/history/${s.id}"><${Big} v=${n0(s.volume_kg)} unit="kg" hint="Ultima: ${s.name}, ${short(s.local_start)} · ${s.sets_done} serie" /></a>` : html`<${Empty} text="Ancora nessun allenamento" />`}
      <div class="chips" style="margin-top:8px">${tp.templates.slice(0, 4).map((t) => html`<a class="chip" href="#/gym/templates">▶ ${t.name}</a>`)}</div>`; } },
  sleep_last: { mod: "sleep", title: "Ultima notte", link: "#/sleep", body() { const r = useApi("/api/sleep/summary?days=7"); if (!r.data) return null; const s = r.data.last_night; if (!s) return html`<${Empty} text="Nessun dato" />`;
    return html`<div class="card-ring">${s.score ? html`<${Ring} value=${s.score} max=${100} size=${84} stroke=${8} label=${n0(s.score)} color=${scoreColor(s.score)} />` : ""}
      <div><${Big} v=${hmin(s.duration_min)} hint="${s.bedtime} → ${s.wake_time} · ${short(s.date)}" />
        <div class="stagebar">${[["deep", "var(--s-deep)"], ["light", "var(--s-light)"], ["rem", "var(--s-rem)"], ["awake", "var(--s-awake)"]].map(([k, c]) => html`<span style="flex-grow:${s[`${k}_min`] || 0};background:${c}"></span>`)}</div></div></div>`; } },
  sleep_avg: { mod: "sleep", title: "Sonno, media 7 notti", link: "#/sleep", body() { const r = useApi("/api/sleep/summary?days=7"); if (!r.data) return null; const a = r.data.avg_7; if (!a.nights) return html`<${Empty} text="Nessuna notte registrata" />`;
    return html`<${Big} v=${hmin(a.duration_min)} hint="${a.nights} notti · a letto ${a.bedtime} · ±${n0(a.bedtime_spread_min)} min${a.score ? ` · punteggio ${n0(a.score)}` : ""}" />`; } },
  food_today: { mod: "food", title: "Calorie di oggi", link: "#/food", body() { if (!meals.value) return null; const { ms, t } = todayFood(), g = goals.value;
    return html`<div class="card-ring"><${Ring} value=${t.calories} max=${g.calories} size=${84} stroke=${8} label=${n0(t.calories)} sub="kcal" color="var(--a-food)" />
      <div class="meters" style="padding:0;flex:1">${["protein", "carbs", "fat"].map((k) => html`<${Meter} label=${{ protein: "Prot.", carbs: "Carb.", fat: "Grassi" }[k]} value=${t[k]} max=${g[k]} color="var(--m-${k})" cols="46px 1fr auto" text=${html`<b>${n0(t[k])}</b>/${n0(g[k])}`} />`)}</div></div>
      <div class="muted small">${ms.length} ${ms.length === 1 ? "pasto" : "pasti"}${g.allDef ? " · obiettivi predefiniti" : ""}</div>`; } },
  nutrition_goals: { mod: "food", title: "Obiettivi nutrizionali", link: "#/food", body() { if (!meals.value) return null; const { t } = todayFood(), g = goals.value;
    return html`<div class="meters" style="padding:0">${MACROS.map((k) => html`<${Meter} label=${LABEL[k]} value=${t[k]} max=${g[k]} color=${k === "calories" ? "var(--a-food)" : `var(--m-${k})`} cols="80px 1fr auto" text=${html`<b>${n0(t[k])}</b>/${n0(g[k])}`} />`)}</div>`; } },
  protein_week: { mod: "food", title: "Proteine, media 7 giorni", link: "#/food/stats", body() { const r = useApi("/api/food/stats/summary?period=week"); if (!r.data) return null;
    const p = r.data.rows.find((x) => x.key === "protein"), k = r.data.rows.find((x) => x.key === "calories");
    if (!r.data.logged_days) return html`<${Empty} text="Nessun pasto negli ultimi 7 giorni" />`;
    return html`<${Big} v=${n0(p.avg)} unit="g" hint="${p.target_pct != null ? `${p.target_pct}% dell'obiettivo · ` : ""}${n0(k.avg)} kcal al giorno · ${r.data.logged_days} giorni registrati" />`; } },
  supplements_today: { mod: "food", title: "Integratori di oggi", body() { if (!catalog.value) return null; const taken = new Set(catalog.value.taken_today || []);
    return html`<div class="chips">${supplements.value.map((c) => html`<button class="chip ${taken.has(c.id) ? "taken" : ""}" onClick=${() => logCatalog(c)}>+ ${c.name}${taken.has(c.id) ? html`<span class="ok">✓</span>` : ""}</button>`)}</div>
      ${!supplements.value.length && html`<${Empty} text="Nessun integratore nel catalogo" />`}`; } },
  readiness: { mod: "home", title: "Prontezza e carico", link: "#/load", body() { const r = useApi("/api/load?days=28"); if (!r.data) return null; const x = r.data.last_readiness, t = r.data.today, z = ZONE[t.zone];
    return html`<a class="plain" href="#/load"><div class="card-ring">${x && html`<${Ring} value=${x.readiness} max=${100} size=${84} stroke=${8} label=${x.readiness} sub="/100" color=${readyColor(x.readiness)} />`}
      <div>${t.ratio != null ? html`<div class="mono" style="font-size:1.1rem">rapporto ${n1(t.ratio)}</div>` : ""}${z ? html`<div class="small" style="color:${z[1]}">${z[0]}</div>` : html`<div class="muted small">carico: servono 4 settimane</div>`}
        <div class="muted small">carico 7 gg ${n0(t.acute)}</div></div></div></a>`; } },
  metric: { mod: "data", title: "Metrica a scelta", configurable: true, titleFor: (it, ms) => ms?.find((m) => m.metric === (it.opts.metric || "steps"))?.label, body(it) {
    const metric = it.opts.metric || "steps", days = Number(it.opts.days) || 14;
    const r = useApi(`/api/metrics/${encodeURIComponent(metric)}?start=${addDays(today(), -(days - 1))}&end=${today()}&aggregate=day`); if (!r.data) return null;
    const d = r.data, f = (v) => Number(v).toLocaleString("it-IT", { maximumFractionDigits: d.decimals ?? 1 });
    if (!d.points.length) return html`<a class="plain" href="#/data/${encodeURIComponent(metric)}"><${Empty} text="Nessun valore nel periodo" /></a>`;
    const last = d.points[d.points.length - 1];
    return html`<a class="plain" href="#/data/${encodeURIComponent(metric)}"><${Big} v=${f(last.v)} unit=${d.unit} hint="${short(last.t)} · media ${f(d.stats.avg)} in ${days} g" /></a>
      ${d.fn === "sum" ? html`<${Bars} labels=${d.points.map(() => "")} series=${[{ label: d.label, color: "var(--a-data)", values: d.points.map((p) => p.v) }]} height=${64} highlightLast unit=" ${d.unit}" fmt=${f} />`
        : html`<${Spark} data=${d.points.map((p) => ({ key: p.t, v: p.v, label: short(p.t) }))} height=${64} min0=${false} fmt=${f} unit=" ${d.unit}" />`}`; } },
  assistant: { mod: "ai", title: "Chiedi all'assistente", size: "wide", body() { const [q, setQ] = useState("");
    return html`<form class="cmd" onSubmit=${(e) => { e.preventDefault(); window.nxOpenAssistant?.(q.trim() || "Com'è andata la settimana?"); setQ(""); }}>
      <input value=${q} onInput=${(e) => setQ(e.target.value)} placeholder="Es. com'è andata la settimana? Aggiungi 5 g di creatina a colazione" aria-label="Domanda" /><button class="btn primary">Chiedi</button></form>`; } },
  coach: { mod: "ai", title: "Report del coach", size: "full", own: true, body() { return html`<${Report} base="/api/coach" title="Report del coach" compact />`; } },
  nutrition_report: { mod: "food", title: "Report dell'alimentazione", size: "full", own: true, body() { return html`<${Report} base="/api/nutrition" title="Report dell'alimentazione" compact />`; } },
};
const MOD_OF = { runs: "runs", activities: "activities", gym: "gym", sleep: "sleep", food: "food" };
const modOn = (m) => !MOD_OF[m] || isOn(MOD_OF[m]);
// stessa disposizione predefinita della versione vecchia, con la card della Palestra
const DEFAULT = [["d1", "run_week"], ["d2", "active_week"], ["d3", "sleep_last"], ["d4", "food_today"], ["d5", "metric", { metric: "steps", days: 14 }], ["d6", "metric", { metric: "sleeping_hr", days: 30 }],
  ["d13", "readiness"], ["d14", "nutrition_goals"], ["d15", "gym_last"], ["d7", "last_activity"], ["d8", "protein_week"], ["d9", "coach"], ["d10", "volume"], ["d11", "records"], ["d12", "assistant"]];
const normalize = (l) => l.filter((c) => CARDS[c.type]).map((c) => ({ id: c.id || `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, type: c.type, title: c.title || null, size: c.size || CARDS[c.type].size || "normal", opts: c.opts || {} }));
const defaultLayout = () => normalize(DEFAULT.map(([id, type, opts]) => ({ id, type, opts })));

const layout = signal(null), editMode = signal(false), metricsList = signal(null);
let saveTimer;
const persist = (l) => { layout.value = l; clearTimeout(saveTimer); saveTimer = setTimeout(() => send("PUT", "/api/dashboard", { layout: l }, { refresh: false }).catch((e) => fail("Dashboard non salvata", e)), 400); };
// ridimensionamento: la card segue subito il puntatore; quando la sua larghezza raggiunge un'altra colonna cambia misura
// (stretta, media, larga) e le altre card si riposizionano. Il trascinamento lo fa SortableJS (vedi Dashboard).
const GAP = 14;
function Card({ item, i }) {
  const def = CARDS[item.type], [label, color] = MOD[def.mod], ed = editMode.value;
  const [preview, setPreview] = useState(null), ref = useRef();
  const change = (fn) => { const l = [...layout.value]; fn(l); persist(l); };
  const size = preview || item.size;
  const title = item.title || (def.titleFor && def.titleFor(item, metricsList.value)) || def.title;
  const resize = (ev) => {
    ev.preventDefault(); ev.stopPropagation();
    const el = ref.current, grid = el.parentElement, cols = getComputedStyle(grid).gridTemplateColumns.split(" ").length;
    const colW = (grid.clientWidth - GAP * (cols - 1)) / cols, startX = ev.clientX, startW = el.getBoundingClientRect().width;
    const sizeOf = (w) => { const span = Math.max(1, Math.min(cols, Math.round((w + GAP) / (colW + GAP)))); return span >= Math.min(3, cols) && cols > 2 ? "full" : span >= 2 ? "wide" : "normal"; };
    let cur = item.size;
    el.classList.add("resizing");
    const move = (e) => {
      const w = Math.max(colW * 0.75, Math.min(grid.clientWidth, startW + e.clientX - startX));
      el.style.width = `${w}px`;
      const next = sizeOf(w);
      if (next !== cur) { cur = next; setPreview(next); }
    };
    const up = () => {
      removeEventListener("pointermove", move); removeEventListener("pointerup", up);
      el.style.width = ""; el.classList.remove("resizing"); setPreview(null);
      if (cur !== item.size) change((l) => { l[i] = { ...item, size: cur }; });
    };
    addEventListener("pointermove", move); addEventListener("pointerup", up);
  };
  const rename = async () => { const t = await ask({ title: "Rinomina la card", input: true, value: item.title || "", placeholder: def.title, ok: "Salva", text: "Lascia vuoto per tornare al titolo originale." }); if (t != null) change((l) => { l[i] = { ...item, title: t || null }; }); };
  return html`<section ref=${ref} data-id=${item.id} class="panel dcard size-${size} ${ed ? "editing" : ""} ${def.own ? "own" : ""}">
    ${(!def.own || ed) && html`<div class="dcard-h"><i class="dot" style="background:${color}"></i><span class="mod">${label}</span><b>${title}</b>
      ${ed ? html`<span class="tools"><${IconBtn} icon="edit" tip="Rinomina" onClick=${rename} />${def.configurable && html`<${IconBtn} icon="gear" tip="Impostazioni della card" onClick=${() => (configItem.value = { item, i })} />`}<${IconBtn} icon="x" kind="danger" tip="Togli" onClick=${() => change((l) => l.splice(i, 1))} /></span>`
        : def.link && html`<a class="open" href=${def.link}>Apri →</a>`}</div>`}
    <div class=${def.own && !ed ? "" : "dcard-b"}>${def.own && ed ? html`<${Empty} text="Il report si vede fuori dalla modifica." />` : html`<${CardBody} def=${def} item=${item} />`}</div>
    ${ed && html`<span class="resize" title="Trascina per cambiare la larghezza" onPointerDown=${resize}></span>`}</section>`;
}
const CardBody = ({ def, item }) => def.body(item) || html`<div class="muted small">Caricamento…</div>`;

const configItem = signal(null);
function ConfigDialog() {
  const c = configItem.value;
  const [f, setF] = useState(null);
  useEffect(() => { setF(c ? { metric: c.item.opts.metric || "steps", days: Number(c.item.opts.days) || 14 } : null); }, [c]);
  if (!c || !f) return null;
  const close = () => (configItem.value = null);
  return html`<${Dialog} title="Impostazioni della card" onClose=${close} onSubmit=${() => { const l = [...layout.value]; l[c.i] = { ...c.item, opts: { metric: f.metric, days: Number(f.days) } }; persist(l); close(); }}>
    <label>Metrica <select class="field" value=${f.metric} onChange=${(e) => setF({ ...f, metric: e.target.value })}>${(metricsList.value || []).map((m) => html`<option value=${m.metric}>${m.category} · ${m.label}</option>`)}</select></label>
    <label>Periodo <select class="field" value=${f.days} onChange=${(e) => setF({ ...f, days: e.target.value })}>${[7, 14, 30, 90].map((n) => html`<option value=${n}>${n} giorni</option>`)}</select></label>
    <div class="actions"><button type="button" class="btn" onClick=${close}>Annulla</button><button class="btn primary">Salva</button></div><//>`;
}

function AddDialog({ onClose }) {
  const present = new Set(layout.value.map((c) => c.type));
  // le card si aggiungono una volta sola; la metrica a scelta anche più volte, con metriche diverse
  const groups = Object.keys(MOD).filter(modOn).map((m) => [m, Object.entries(CARDS).filter(([type, d]) => d.mod === m && (d.configurable || !present.has(type)))]).filter(([, l]) => l.length);
  return html`<${Dialog} wide title="Aggiungi una card" onClose=${onClose}>
    ${!groups.length && html`<p class="note">Tutte le card sono già nella dashboard.</p>`}
    ${groups.map(([m, list]) => html`<div><div class="lab-up"><i class="dot" style="background:${MOD[m][1]}"></i> ${MOD[m][0]}</div><div class="chips">
      ${list.map(([type, d]) => html`<button type="button" class="chip" onClick=${() => { const it = normalize([{ type }])[0]; persist([...layout.value, it]); onClose(); notify(`Card «${d.title}» aggiunta`); if (d.configurable) configItem.value = { item: it, i: layout.value.length - 1 }; }}>+ ${d.title}</button>`)}</div></div>`)}
    <div class="actions"><button type="button" class="btn" onClick=${onClose}>Chiudi</button></div><//>`;
}

export function Dashboard() {
  const [adding, setAdding] = useState(false), gridRef = useRef();
  useEffect(() => {
    loadFood().catch(() => {});
    getJson("/api/metrics").then((d) => (metricsList.value = d.metrics)).catch(() => {});
    getJson("/api/dashboard").then((d) => (layout.value = d.layout ? normalize(d.layout) : defaultLayout())).catch(() => (layout.value = defaultLayout()));
  }, []);
  enabled.value;
  const l = layout.value, ed = editMode.value, s = sync.value;
  const reset = async () => { if (!(await ask({ title: "Ripristinare la dashboard predefinita?", text: "Le card aggiunte, tolte o rinominate tornano come all'inizio.", ok: "Ripristina" }))) return;
    try { await authFetch("/api/dashboard", { method: "DELETE" }); layout.value = defaultLayout(); notify("Dashboard predefinita ripristinata"); } catch (e) { fail("Non ripristinata", e); } };
  const shown = (l || []).filter((c) => modOn(CARDS[c.type].mod));
  // in modifica le card si trascinano: le altre si spostano mentre trascini, così si vede subito dove va a finire
  useEffect(() => {
    if (!ed || !gridRef.current) return;
    const sortable = Sortable.create(gridRef.current, { animation: 180, draggable: ".dcard", forceFallback: true, fallbackTolerance: 4,
      filter: ".resize, button, a, input, select, textarea", preventOnFilter: false, ghostClass: "dcard-ghost", chosenClass: "dcard-chosen", dragClass: "dcard-drag",
      onEnd(e) {
        const { item, from, oldIndex, newIndex } = e;
        if (oldIndex === newIndex) return;
        // il DOM lo riordina Preact: si rimette la card dov'era e si cambia l'ordine nei dati
        from.removeChild(item); from.insertBefore(item, from.children[oldIndex] || null);
        const cur = layout.value, ids = cur.filter((c) => modOn(CARDS[c.type].mod)).map((c) => c.id);
        const [moved] = ids.splice(oldIndex, 1); ids.splice(newIndex, 0, moved);
        persist([...ids.map((id) => cur.find((c) => c.id === id)), ...cur.filter((c) => !ids.includes(c.id))]);
      } });
    return () => sortable.destroy();
  }, [ed, !!l]);
  return html`<div class="page-head"><h1>Dashboard</h1><span class="muted">${cap(F.long.format(new Date()))}</span><span class="sync ${s.state}">${s.text}</span>
      ${ed && html`<button class="btn sm" onClick=${() => setAdding(true)}>+ Aggiungi card</button><button class="btn sm" onClick=${reset}>Ripristina predefinita</button>`}
      <button class="btn sm ${ed ? "primary" : ""}" onClick=${() => (editMode.value = !ed)}>${ed ? "Fine" : "Modifica"}</button></div>
    ${ed && html`<p class="page-sub">Trascina una card per spostarla, tira la maniglia in basso a destra per allargarla o stringerla. Le modifiche si salvano subito e valgono su tutti i dispositivi.</p>`}
    ${!l ? html`<${Loading} />` : html`<div class="dgrid" ref=${gridRef}>${shown.map((item) => html`<${Card} item=${item} key=${item.id} i=${l.indexOf(item)} />`)}
      ${!shown.length && html`<div class="panel empty">Nessuna card. Premi Modifica e poi Aggiungi card.</div>`}</div>`}
    ${adding && html`<${AddDialog} onClose=${() => setAdding(false)} />`}<${ConfigDialog} /><${FoodOverlays} />`;
}

// =================== Carico e recupero ===================
export function Load() {
  const [n, setN] = useState(60);
  const r = useApi(`/api/load?days=${n}`, { keep: true });
  return html`<a class="back" href="#/">← Dashboard</a>
    <${PageHead} title="Carico e recupero" sub="Carico = minuti × intensità di ogni allenamento. Prontezza = HRV e FC nel sonno rispetto alla tua media, più il sonno della notte. Stime, non dati medici." />
    <div><${Seg} value=${n} onChange=${setN} label="Periodo" options=${[[30, "30 giorni"], [60, "60 giorni"], [90, "90 giorni"]]} /></div>
    <${Wait} r=${r}>${(d) => { const t = d.today, x = d.last_readiness, s = d.series, z = ZONE[t.zone];
      return html`<${Kv} wide items=${[["Prontezza", x ? html`<span style="color:${readyColor(x.readiness)}">${x.readiness}</span><small class="muted">/100</small>` : "–"],
          ["Rapporto acuto/cronico", t.ratio != null ? html`${n1(t.ratio)} ${z ? html`<small style="color:${z[1]}">${z[0]}</small>` : ""}` : "servono 4 settimane"], ["Carico 7 giorni", n0(t.acute)], ["Media 4 settimane", n0(t.chronic)],
          x?.hrv && ["HRV", `${n0(x.hrv)} ms`], x?.resting_hr && ["FC a riposo", `${n0(x.resting_hr)} bpm`]]} />
        <${Panel} title="Carico giornaliero"><div class="chart-pad"><${Bars} labels=${s.map((y) => short(y.date))} series=${[{ label: "carico", color: "var(--accent)", values: s.map((y) => y.load) }]} height=${180} every=${Math.ceil(n / 8)} /></div><//>
        <div class="grid2">
          <${Panel} title="Rapporto acuto/cronico" right=${html`<span class="right">fascia verde 0,8–1,3: in linea con le ultime settimane</span>`}><div class="chart-pad">
            <${Line} series=${[{ points: s.map((y, i) => [i, y.ratio]), color: "var(--ink)" }]} height=${180} yMin=${0.3} yMax=${2} yFmt=${n1} xFmt=${(i) => (s[Math.round(i)] ? short(s[Math.round(i)].date) : "")}
              bands=${[{ from: 0.8, to: 1.3, color: "var(--ok)" }, { from: 1.5, to: 2, color: "var(--danger)" }]} /></div><//>
          <${Panel} title="Prontezza"><div class="chart-pad"><${Spark} data=${s.filter((y) => y.readiness != null).map((y) => ({ key: y.date, v: y.readiness, label: short(y.date) }))} height=${180} unit="/100" /></div><//>
        </div>`; }}<//>`;
}
