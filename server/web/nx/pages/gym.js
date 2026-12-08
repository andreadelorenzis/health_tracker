// Gym: Summary, Programs (with editor), Exercises, History, Measurements and photos.
import { html, signal, useState, useEffect, useRef, ls, todayKey, addDays, dateOf, weekStart, cap, n0, n1, short, F, dur, hmS, localInput,
  useApi, getJson, authFetch, authJson, send, invalidate, notify, fail, later, ask, go,
  PageHead, Panel, Seg, Bars, Line, Meter, Kv, Wait, Loading, Dialog, Icon, IconBtn, usePage } from "../lib.js";

export const TABS = [["#/gym", "Riepilogo"], ["#/gym/templates", "Programmi"], ["#/gym/exercises", "Esercizi"], ["#/gym/history", "Storico"], ["#/gym/body", "Misure e foto"]];
export const KINDS = { straight: "Serie classiche", circuit: "Circuito", emom: "EMOM", amrap: "AMRAP", interval: "Intervalli" };
// superset and circuit are the same thing: alternating exercises, one set each (round N is set N of each one)
export const kindLabel = (k) => (k === "superset" ? KINDS.circuit : KINDS[k] || k);
const isCircuit = (k) => k === "superset" || k === "circuit";
// circuits of old programs had «rounds» repeating the sets: they become sets, one round per set
const flatRounds = (b) => (isCircuit(b.kind) ? { ...b, kind: "circuit", exercises: b.exercises.map((e) => ({ ...e, sets: Array.from({ length: b.rounds || 1 }, () => e.sets).flat() })), rounds: 1 } : b);
export const SET_TYPES = { warmup: "Riscaldamento", normal: "Normale", drop: "Drop set", failure: "A cedimento", amrap: "Max ripetizioni" };
export const kg = (v) => (v == null ? "" : `${Number(v).toLocaleString("it-IT", { maximumFractionDigits: 2 })} kg`);
export const exImg = (id, n = 0) => `/api/gym/exercises/${encodeURIComponent(id)}/image/${n}`;
export const setTarget = (s) => {
  const reps = s.target_reps_max ? `${s.target_reps}-${s.target_reps_max}` : s.target_reps ?? s.reps;
  const bits = [];
  if (reps != null) bits.push(`${reps} rip.`);
  if (s.target_weight_kg ?? s.weight_kg) bits.push(kg(s.target_weight_kg ?? s.weight_kg));
  if (s.target_duration_s ?? s.duration_s) bits.push(dur(s.target_duration_s ?? s.duration_s));
  return bits.join(" × ") || "libera";
};
export const setDone = (s) => [s.reps != null ? `${s.reps}` : "", s.weight_kg ? kg(s.weight_kg) : "", s.duration_s ? dur(s.duration_s) : ""].filter(Boolean).join(" × ");
export const uuid4 = () => (crypto.randomUUID ? crypto.randomUUID() : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => { const r = (Math.random() * 16) | 0; return (c === "x" ? r : (r & 3) | 8).toString(16); }));

export const Thumb = ({ id, images, size = 40 }) => images
  ? html`<img class="exthumb" src=${exImg(id)} alt="" loading="lazy" style="width:${size}px;height:${size}px;object-fit:cover" />`
  : html`<span class="exthumb" style="width:${size}px;height:${size}px"><${Icon} name="dumbbell" size=${Math.round(size * 0.5)} /></span>`;

export async function startWorkout(templateId) {
  try { await send("POST", "/api/gym/sessions", { template_id: templateId, id: uuid4() }); go("#/gym/session"); }
  catch (e) { fail("Non riesco ad avviare l'allenamento", e); }
}

// ---------- picking an exercise from the library (or creating a new one) ----------
export const pickState = signal(null);
export const pickExercise = () => new Promise((resolve) => { pickState.value = { resolve }; });
export function Picker() {
  const s = pickState.value;
  const [q, setQ] = useState(""), [res, setRes] = useState(null), [creating, setCreating] = useState(null);
  useEffect(() => { if (!s) { setQ(""); setRes(null); setCreating(null); return; }
    const t = setTimeout(() => getJson(`/api/gym/exercises?q=${encodeURIComponent(q.trim())}&limit=40`).then(setRes).catch(() => {}), 200); return () => clearTimeout(t); }, [q, !!s]);
  if (!s) return null;
  const close = (v) => { pickState.value = null; s.resolve(v); };
  const make = async () => {
    if (creating.name.trim().length < 2) return;
    try { const e = await send("POST", "/api/gym/exercises", { name: creating.name.trim(), primary_muscles: creating.muscle ? [creating.muscle] : [] }); close({ ...e, images: 0 }); }
    catch (e) { fail("Esercizio non creato", e); }
  };
  return html`<${Dialog} wide title="Scegli un esercizio" onClose=${() => close(null)}>
    ${creating ? html`<div style="display:grid;gap:8px"><input class="field" value=${creating.name} onInput=${(e) => setCreating({ ...creating, name: e.target.value })} aria-label="Nome dell'esercizio" autoFocus />
        <select class="field" value=${creating.muscle} onChange=${(e) => setCreating({ ...creating, muscle: e.target.value })}><option value="">Muscolo principale (facoltativo)</option>${Object.entries(res?.muscles || {}).map(([k, v]) => html`<option value=${k}>${v}</option>`)}</select>
        <div class="actions"><button type="button" class="btn" onClick=${() => setCreating(null)}>Indietro</button><button type="button" class="btn primary" onClick=${make}>Crea e aggiungi</button></div></div>`
      : html`<input class="field" placeholder="Cerca: panca, squat, curl… (anche in inglese)" value=${q} onInput=${(e) => setQ(e.target.value)} autoFocus />
        <div class="results" style="max-height:360px">${(res?.exercises || []).map((e) => html`<button type="button" class="pick" onClick=${() => close(e)}><${Thumb} id=${e.id} images=${e.images} size=${34} />
          <span><b>${e.name}</b><br /><small>${e.muscles_it.join(", ")}${e.equipment_it ? ` · ${e.equipment_it}` : ""}</small></span></button>`)}
          ${res && !res.exercises.length && html`<div class="empty">Nessun esercizio trovato.</div>`}</div>
        ${q.trim().length >= 2 && html`<button type="button" class="btn" onClick=${() => setCreating({ name: q.trim(), muscle: "" })}>+ Crea «${q.trim()}»</button>`}`}
    <div class="actions"><button type="button" class="btn" onClick=${() => close(null)}>Annulla</button></div><//>`;
}

// ---------- Summary ----------
const lastAgo = (s) => { if (!s) return "–"; const d = Math.round((dateOf(todayKey()) - dateOf(s.local_start.slice(0, 10))) / 864e5); return d === 0 ? "oggi" : d === 1 ? "ieri" : `${d} giorni fa`; };
function SessionsTable({ list, records }) {
  const recIds = new Set(records || []);
  return html`<div class="scroll"><table class="wide">
    <thead><tr><th>Data</th><th>Allenamento</th><th class="n">Durata</th><th class="n">Serie</th><th class="n">Volume</th><th class="n">Fatica</th></tr></thead>
    <tbody>${list.map((s) => html`<tr class="hov link" key=${s.id} onClick=${() => go(s.status === "in_progress" ? "#/gym/session" : `#/gym/history/${s.id}`)}>
      <td>${cap(F.wd.format(dateOf(s.local_start)))} <span class="muted mono">${s.local_start.slice(11, 16)}</span></td>
      <td class="name"><b>${s.name}</b>${s.status === "in_progress" && html`<span class="tag acc">in corso</span>`}${recIds.has(s.id) && html`<span class="tag acc">record</span>`}<span class="sub">${s.exercises.map((e) => e.name).slice(0, 4).join(" · ")}${s.exercises.length > 4 ? "…" : ""}</span></td>
      <td class="n">${hmS(s.duration_s)}</td><td class="n">${s.sets_done}</td><td class="n">${s.volume_kg ? `${n0(s.volume_kg)} kg` : "–"}</td><td class="n">${s.rpe ? `${n0(s.rpe)}/10` : "–"}</td></tr>`)}</tbody></table></div>`;
}

export function Overview() {
  const r = useApi(["/api/gym/progress?days=84", "/api/gym/sessions?limit=8", "/api/gym/templates"]);
  return html`<${PageHead} title="Palestra" tabs=${TABS} current="#/gym" /><${Wait} r=${r}>${([p, ss, tp]) => {
    const a = p.active, w0 = weekStart(todayKey());
    const weeks = Array.from({ length: 12 }, (_, i) => { const s = addDays(w0, -7 * (11 - i)); return { s, w: p.weekly.find((x) => x.week.slice(0, 10) === s) }; });
    const lastWeek = p.weekly[p.weekly.length - 1], mx = p.muscles_7[0]?.sets || 1;
    return html`${a && html`<a class="active-banner" href="#/gym/session"><${Icon} name="timer" size=${20} /><span><b>Allenamento in corso: ${a.name}</b><br /><small>${a.sets_done}/${a.sets_total} serie · iniziato alle ${F.time.format(new Date(a.started_at))} · tocca per continuare</small></span></a>`}
      <div class="cols"><div class="stack">
        ${!a && html`<${Panel} title="Inizia un allenamento"><div class="start-grid">
          ${tp.templates.map((t) => html`<button class="start" onClick=${() => startWorkout(t.id)}><span class="go"><${Icon} name="play" size=${14} /></span><b>${t.name}</b><small>${t.exercise_count} esercizi · ${t.set_count} serie</small></button>`)}
          <button class="start" onClick=${() => startWorkout(null)}><span class="go"><${Icon} name="plus" size=${14} /></span><b>Allenamento libero</b><small>aggiungi gli esercizi strada facendo</small></button></div><//>`}
        <${Panel} title="Ultime sessioni" right=${html`<a class="right" href="#/gym/history" style="text-decoration:none">tutto lo storico →</a>`}>
          ${ss.sessions.length ? html`<${SessionsTable} list=${ss.sessions} />` : html`<div class="empty">Ancora nessun allenamento registrato.</div>`}<//>
      </div><aside class="side">
        <${Kv} items=${[["Sessioni (30 gg)", p.weekly.filter((x) => x.week >= addDays(todayKey(), -35)).reduce((s, x) => s + x.sessions, 0)], ["Volume settimana", lastWeek && lastWeek.week.slice(0, 10) === w0 ? `${n0(lastWeek.volume_kg)} kg` : "0 kg"], ["Serie settimana", lastWeek && lastWeek.week.slice(0, 10) === w0 ? lastWeek.sets : 0], ["Ultimo allenamento", lastAgo(ss.sessions.find((x) => x.status === "completed"))]]} />
        <${Panel} title="Volume per settimana" right=${html`<span class="right">kg, senza riscaldamento</span>`}><div class="chart-pad">
          <${Bars} labels=${weeks.map((x) => short(x.s))} series=${[{ label: "volume", color: "var(--accent)", values: weeks.map((x) => x.w?.volume_kg || 0) }]} height=${150} highlightLast unit=" kg" every=${3} /></div><//>
        <${Panel} title="Muscoli allenati" right=${html`<span class="right">serie, 7 giorni</span>`}>${p.muscles_7.length ? html`<div class="meters">${p.muscles_7.map((m) => html`<${Meter} label=${cap(m.muscle_it)} value=${m.sets} max=${mx} text=${html`<b>${m.sets}</b>`} cols="110px 1fr auto" />`)}</div>` : html`<div class="empty">Nessuna serie negli ultimi 7 giorni.</div>`}<//>
        <${Panel} title="Record recenti">${p.records.length ? html`<table><tbody>${p.records.map((x) => html`<tr class="hov link" onClick=${() => go(`#/gym/exercises/${encodeURIComponent(x.exercise_id)}`)}><td class="name">${x.name}<span class="sub">${x.set} · ${(x.labels || []).join(", ")}${x.previous_text ? ` (prima ${x.previous_text})` : ""}</span></td><td class="n muted">${short(x.date)}</td></tr>`)}</tbody></table>`
          : html`<div class="empty">I record compaiono quando superi un tuo massimo: più peso, più ripetizioni con lo stesso peso, 1RM stimato o volume della serie.</div>`}<//>
      </aside></div><${Picker} />`; }}<//>`;
}

// ---------- Programs ----------
export function Templates() {
  const r = useApi(["/api/gym/templates", "/api/gym/templates?archived=true", "/api/gym/sessions/active"]);
  const [hidden, setHidden] = useState([]);
  const act = async (fn, msg) => { try { await fn(); notify(msg); } catch (e) { fail("Non riuscito", e); } };
  return html`<${PageHead} title="Palestra" tabs=${TABS} current="#/gym/templates" sub="I programmi sono il punto di partenza: durante l'allenamento puoi cambiare tutto e salvare le modifiche nel programma solo se vuoi." />
    <${Wait} r=${r}>${([{ templates }, arch, active]) => { const locked = !!active.session, old = arch.templates.filter((t) => t.archived && !hidden.includes(t.id));
      return html`${locked && html`<div class="notice">C'è un allenamento in corso: i programmi si modificano dopo averlo terminato, oppure con «Salva programma» dall'allenamento.</div>`}
        <${TplList} list=${templates} locked=${locked} act=${act} />
        ${old.length > 0 && html`<${Panel} title=${html`Archiviati <small>(${old.length})</small>`}><table><tbody>${old.map((t) => html`<tr class="hov"><td><b>${t.name}</b></td>
          <td class="acts">${!locked && html`<${IconBtn} icon="restore" tip="Ripristina" onClick=${() => act(() => authFetch(`/api/gym/templates/${t.id}/archive?archived=false`, { method: "POST" }).then(invalidate), `«${t.name}» ripristinato`)} />
            <${IconBtn} icon="trash" kind="danger" tip="Elimina" onClick=${() => later(`«${t.name}» eliminato`, { apply: () => setHidden((h) => [...h, t.id]), revert: () => setHidden((h) => h.filter((x) => x !== t.id)), commit: () => authFetch(`/api/gym/templates/${t.id}`, { method: "DELETE" }) })} />`}</td></tr>`)}</tbody></table><//>`}`; }}<//>`;
}
function TplList({ list, locked, act }) {
  const { part, pager } = usePage(list, 10, ["‹ Precedenti", "Successivi ›"]);
  return html`<${Panel} title="I miei programmi" right=${html`<span class="right">${list.length}</span>${!locked && html`<a class="btn primary sm" href="#/gym/templates/new">+ Aggiungi</a>`}`}>
    ${list.length ? html`<div class="scroll"><table class="wide">
      <thead><tr><th>Programma</th><th class="n">Esercizi</th><th class="n">Serie</th><th></th></tr></thead>
      <tbody>${part.map((t) => html`<tr class="hov" key=${t.id}>
        <td class="name"><b>${t.name}</b><span class="sub">${t.blocks.flatMap((b) => b.exercises.map((e) => e.name)).join(" · ")}</span>${t.notes && html`<span class="sub">${t.notes}</span>`}</td>
        <td class="n">${t.exercise_count}</td><td class="n">${t.set_count}</td>
        <td class="acts">${!locked && html`<${IconBtn} icon="play" kind="go" tip="Inizia" onClick=${() => startWorkout(t.id)} /><${IconBtn} icon="edit" tip="Modifica" onClick=${() => go(`#/gym/templates/${t.id}`)} />
          <${IconBtn} icon="copy" tip="Duplica" onClick=${() => act(() => send("POST", `/api/gym/templates/${t.id}/duplicate`, {}), `«${t.name}» duplicato`)} />
          <${IconBtn} icon="archive" tip="Archivia" onClick=${() => act(() => send("POST", `/api/gym/templates/${t.id}/archive`, {}), `«${t.name}» archiviato`)} />`}</td></tr>`)}</tbody></table></div>${pager}`
      : html`<div class="empty">Nessun programma. Creane uno con + Aggiungi, oppure chiedi all'assistente.</div>`}<//>`;
}

export function TemplateEditor({ params }) {
  const id = params[1];
  const r = useApi(id === "new" ? null : `/api/gym/templates/${id}`);
  const [d, setD] = useState(null);
  useEffect(() => { if (id === "new") setD({ name: "", notes: "", blocks: [] }); else if (r.data && !d) setD(structuredClone({ name: r.data.name, notes: r.data.notes, blocks: r.data.blocks.map(flatRounds) })); }, [r.data]);
  if (!d) return html`<a class="back" href="#/gym/templates">← Programmi</a>${r.error ? html`<div class="panel empty">${r.error.message}</div>` : html`<${Loading} />`}`;
  const ed = (fn) => { const x = structuredClone(d); fn(x); setD(x); };
  const num = (v) => (v === "" || v == null ? null : Number(v));
  const move = (arr, i, dir) => { const j = i + dir; if (j >= 0 && j < arr.length) [arr[i], arr[j]] = [arr[j], arr[i]]; };
  const addEx = async (bi) => { const ex = await pickExercise(); if (!ex) return; ed((x) => x.blocks[bi].exercises.push({ exercise_id: ex.id, name: ex.name, rest_s: ex.category === "stretching" ? null : 90,
    sets: [{ type: "normal", reps: 10, weight_kg: null }, { type: "normal", reps: 10 }, { type: "normal", reps: 10 }]})); };
  const addBlock = async (kind) => { const ex = await pickExercise(); ed((x) => { x.blocks.push({ kind, rounds: 1, name: "", exercises: ex ? [{ exercise_id: ex.id, name: ex.name, rest_s: 90, sets: [{ type: "normal", reps: 10 }, { type: "normal", reps: 10 }, { type: "normal", reps: 10 }] }] : [] }); }); };
  const save = async () => {
    if (!d.name.trim()) { notify("Dai un nome al programma", true); return; }
    const blocks = d.blocks.filter((b) => b.exercises.length).map((b) => ({ ...b, exercises: b.exercises.map(({ name, ...e }) => e) }));
    try { if (id === "new") await send("POST", "/api/gym/templates", { ...d, blocks }); else await send("PUT", `/api/gym/templates/${id}`, { ...d, blocks }); notify(`«${d.name}» salvato`); go("#/gym/templates"); }
    catch (e) { fail("Programma non salvato", e); }
  };
  return html`<a class="back" href="#/gym/templates">← Programmi</a>
    <${PageHead} title=${id === "new" ? "Nuovo programma" : `Modifica ${r.data?.name || ""}`} />
    <${Panel} pad><div style="display:grid;gap:8px"><input class="field" placeholder="Nome (es. Spinta A, Gambe, Full body)" maxlength="120" value=${d.name} onInput=${(e) => ed((x) => (x.name = e.target.value))} />
      <input class="field" placeholder="Note (facoltative)" value=${d.notes} onInput=${(e) => ed((x) => (x.notes = e.target.value))} /></div><//>
    ${d.blocks.map((b, bi) => html`<${Panel} key=${bi} title=${html`<select class="field" value=${b.kind} onChange=${(e) => ed((x) => { x.blocks[bi] = flatRounds({ ...x.blocks[bi], kind: e.target.value }); })}>${Object.entries(KINDS).filter(([k]) => k === "straight" || k === "circuit" || k === b.kind).map(([k, l]) => html`<option value=${k}>${l}</option>`)}</select>`}
      right=${html`<input class="field" style="flex:1;min-width:140px" placeholder="Nome del blocco (es. Riscaldamento)" value=${b.name || ""} onInput=${(e) => ed((x) => (x.blocks[bi].name = e.target.value))} />
        ${!["straight", "circuit"].includes(b.kind) && html`<label class="small muted" style="display:flex;gap:4px;align-items:center">Giri <input class="field numin" style="width:52px" type="number" min="1" max="50" value=${b.rounds || 1} onChange=${(e) => ed((x) => (x.blocks[bi].rounds = num(e.target.value)))} /></label>`}
        ${["emom", "amrap"].includes(b.kind) && html`<label class="small muted" style="display:flex;gap:4px;align-items:center">Minuti <input class="field numin" style="width:52px" type="number" min="1" value=${b.time_cap_s ? b.time_cap_s / 60 : ""} onChange=${(e) => ed((x) => (x.blocks[bi].time_cap_s = e.target.value ? Number(e.target.value) * 60 : null))} /></label>`}
        ${b.kind === "interval" && html`<label class="small muted" style="display:flex;gap:4px;align-items:center">Lavoro s <input class="field numin" style="width:52px" type="number" min="1" value=${b.work_s ?? ""} onChange=${(e) => ed((x) => (x.blocks[bi].work_s = num(e.target.value)))} /></label>
          <label class="small muted" style="display:flex;gap:4px;align-items:center">Recupero s <input class="field numin" style="width:52px" type="number" min="0" value=${b.rest_s ?? ""} onChange=${(e) => ed((x) => (x.blocks[bi].rest_s = num(e.target.value)))} /></label>`}
        <${IconBtn} icon="up" tip="Sposta su" onClick=${() => ed((x) => move(x.blocks, bi, -1))} /><${IconBtn} icon="down" tip="Sposta giù" onClick=${() => ed((x) => move(x.blocks, bi, 1))} />
        <${IconBtn} icon="trash" kind="danger" tip="Togli blocco" onClick=${() => ed((x) => x.blocks.splice(bi, 1))} />`}>
      ${b.kind === "circuit" && html`<p class="note pad" style="margin:0">Circuito: gli esercizi si alternano, una serie a testa. Il giro 1 è la prima serie di ognuno, il giro 2 la seconda, e così via.</p>`}
      ${b.exercises.map((e, ei) => html`<div class="tpl-ex" key=${ei}>
        <div class="tpl-ex-h"><${Thumb} id=${e.exercise_id} images=${e.exercise_id && !e.exercise_id.startsWith("custom-") ? 1 : 0} size=${34} /><b>${e.name || e.exercise_id}</b>
          <label class="small muted" style="display:flex;gap:4px;align-items:center">Recupero <input class="field numin" style="width:60px" type="number" min="0" value=${e.rest_s ?? ""} onChange=${(ev) => ed((x) => (x.blocks[bi].exercises[ei].rest_s = num(ev.target.value)))} /> s</label>
          <span style="flex:1"></span><${IconBtn} icon="swap" tip="Cambia esercizio, tenendo le serie" onClick=${async () => { const ex = await pickExercise(); if (ex) ed((x) => Object.assign(x.blocks[bi].exercises[ei], { exercise_id: ex.id, name: ex.name })); }} />
          <${IconBtn} icon="up" tip="Sposta su" onClick=${() => ed((x) => move(x.blocks[bi].exercises, ei, -1))} /><${IconBtn} icon="down" tip="Sposta giù" onClick=${() => ed((x) => move(x.blocks[bi].exercises, ei, 1))} />
          <${IconBtn} icon="trash" kind="danger" tip="Togli esercizio" onClick=${() => ed((x) => x.blocks[bi].exercises.splice(ei, 1))} /></div>
        <div class="scroll"><table class="sets"><thead><tr><th>#</th><th>Tipo</th><th class="n">Rip.</th><th class="n">Max</th><th class="n">kg</th><th class="n">Sec.</th><th></th></tr></thead>
          <tbody>${e.sets.map((s, si) => html`<tr key=${si}><td class="mono muted">${s.type === "warmup" ? "R" : si + 1}</td>
            <td><select class="field" value=${s.type || "normal"} onChange=${(ev) => ed((x) => (x.blocks[bi].exercises[ei].sets[si].type = ev.target.value))}>${Object.entries(SET_TYPES).map(([k, l]) => html`<option value=${k}>${l}</option>`)}</select></td>
            ${["reps", "reps_max", "weight_kg", "duration_s"].map((k) => html`<td class="n"><input class="field numin" style="width:66px" type="number" min="0" step=${k === "weight_kg" ? 0.25 : 1} value=${s[k] ?? ""} onChange=${(ev) => ed((x) => (x.blocks[bi].exercises[ei].sets[si][k] = num(ev.target.value)))} /></td>`)}
            <td><${IconBtn} icon="up" tip="Sposta su" onClick=${() => ed((x) => move(x.blocks[bi].exercises[ei].sets, si, -1))} /><${IconBtn} icon="x" kind="danger" tip="Togli serie" disabled=${e.sets.length <= 1} onClick=${() => ed((x) => x.blocks[bi].exercises[ei].sets.splice(si, 1))} /></td></tr>`)}</tbody></table></div>
        <button class="linkbtn" onClick=${() => ed((x) => { const l = x.blocks[bi].exercises[ei].sets; l.push({ ...(l[l.length - 1] || { type: "normal" }) }); })}>+ Aggiungi serie</button></div>`)}
      <div class="pad"><button class="btn sm" onClick=${() => addEx(bi)}><${Icon} name="plus" size=${14} /> Aggiungi esercizio</button></div><//>`)}
    <div class="actions" style="justify-content:space-between"><span style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" onClick=${() => addBlock("straight")}>+ Blocco di serie</button><button class="btn" onClick=${() => addBlock("circuit")}>+ Circuito</button></span>
      <span style="display:flex;gap:8px"><a class="btn" href="#/gym/templates">Annulla</a><button class="btn primary" onClick=${save}>Salva programma</button></span></div><${Picker} />`;
}

// ---------- Exercises ----------
export function Exercises() {
  const [q, setQ] = useState(ls.get("gymQ", "")), [m, setM] = useState(ls.get("gymMuscle", "")), [qq, setQq] = useState(q), [dlg, setDlg] = useState(null);
  useEffect(() => { const t = setTimeout(() => { setQq(q); ls.set("gymQ", q); }, 300); return () => clearTimeout(t); }, [q]);
  const r = useApi(`/api/gym/exercises?q=${encodeURIComponent(qq)}&muscle=${encodeURIComponent(m)}&limit=300`, { keep: true });
  const list = r.data?.exercises || [];
  const { part, pager } = usePage(list, 24, ["‹ Precedenti", "Successivi ›"]);
  const create = async () => { if (dlg.name.trim().length < 2) return; try { const e = await send("POST", "/api/gym/exercises", { name: dlg.name.trim(), primary_muscles: dlg.muscle ? [dlg.muscle] : [], video_url: dlg.video.trim() }); setDlg(null); go(`#/gym/exercises/${encodeURIComponent(e.id)}`); } catch (e) { fail("Esercizio non creato", e); } };
  return html`<${PageHead} title="Palestra" tabs=${TABS} current="#/gym/exercises" />
    <div style="display:flex;gap:8px;flex-wrap:wrap"><input class="field" style="flex:1;min-width:200px" placeholder="Cerca un esercizio (anche in inglese)" value=${q} onInput=${(e) => setQ(e.target.value)} />
      <select class="field" value=${m} onChange=${(e) => { setM(e.target.value); ls.set("gymMuscle", e.target.value); }}><option value="">Tutti i muscoli</option>${Object.values(r.data?.muscles || {}).map((x) => html`<option>${x}</option>`)}</select>
      <button class="btn" onClick=${() => setDlg({ name: "", muscle: "", video: "" })}>+ Esercizio personalizzato</button></div>
    ${!r.data ? html`<${Loading} />` : html`<div class="ex-grid">${part.map((e) => html`<a class="panel ex-card" href="#/gym/exercises/${encodeURIComponent(e.id)}"><${Thumb} id=${e.id} images=${e.images} size=${56} />
        <span><b>${e.name}</b><small>${e.muscles_it.join(", ")}${e.equipment_it ? ` · ${e.equipment_it}` : ""}</small></span></a>`)}
      ${!list.length && html`<div class="panel empty">Nessun esercizio trovato.</div>`}</div>${pager && html`<div class="panel">${pager}</div>`}`}
    ${dlg && html`<${Dialog} title="Esercizio personalizzato" onClose=${() => setDlg(null)} onSubmit=${create}>
      <label>Nome <input class="field" required maxlength="120" value=${dlg.name} onInput=${(e) => setDlg({ ...dlg, name: e.target.value })} autoFocus /></label>
      <label>Muscolo principale <select class="field" value=${dlg.muscle} onChange=${(e) => setDlg({ ...dlg, muscle: e.target.value })}><option value="">–</option>${Object.entries(r.data?.muscles || {}).map(([k, v]) => html`<option value=${k}>${v}</option>`)}</select></label>
      <label>Link a un video tutorial (facoltativo) <input class="field" value=${dlg.video} onInput=${(e) => setDlg({ ...dlg, video: e.target.value })} placeholder="https://…" /></label>
      <div class="actions"><button type="button" class="btn" onClick=${() => setDlg(null)}>Annulla</button><button class="btn primary">Crea</button></div><//>`}`;
}

export function Exercise({ params }) {
  const id = decodeURIComponent(params[1]);
  const r = useApi(`/api/gym/exercises/${encodeURIComponent(id)}`);
  const [vd, setVd] = useState(null);
  return html`<a class="back" href="#/gym/exercises">← Esercizi</a><${Wait} r=${r}>${(e) => { const h = e.history;
    const del = async () => { if (await ask({ title: "Eliminare questo esercizio personalizzato?", ok: "Elimina", danger: true })) { try { await authFetch(`/api/gym/exercises/${encodeURIComponent(id)}`, { method: "DELETE" }); go("#/gym/exercises"); } catch (err) { fail("Non eliminato", err); } } };
    return html`<${PageHead} title=${e.name} sub="${e.name_en && e.name_en !== e.name ? `${e.name_en} · ` : ""}${e.muscles_it.join(", ")}${e.equipment_it ? ` · ${e.equipment_it}` : ""}${e.level ? ` · ${e.level}` : ""}" />
      <div class="cols"><div class="stack">
        <${Progress} h=${h} />
        <${Records} r=${h.records} />
        ${e.instructions.length > 0 && html`<${Panel} title=${html`Come si esegue <small>(in inglese)</small>`}><ol class="steps-list">${e.instructions.map((s) => html`<li>${s}</li>`)}</ol><//>`}
        ${e.notes && html`<${Panel} title="Note" pad><p style="margin:0">${e.notes}</p><//>`}
      </div><aside class="side">
        ${e.images > 0 && html`<div class="ex-imgs">${Array.from({ length: e.images }, (_, i) => html`<img src=${exImg(e.id, i)} alt="Posizione ${i + 1}" class="ex-img" />`)}</div>`}
        <div style="display:flex;gap:8px;flex-wrap:wrap">${e.video_url && html`<a class="btn" href=${e.video_url} target="_blank" rel="noopener"><${Icon} name="play" size=${14} /> Video tutorial</a>`}
          <a class="btn" href=${e.video_search} target="_blank" rel="noopener">Cerca video</a><button class="btn" onClick=${() => setVd(e.video_url || "")}>Imposta link video</button></div>
        ${e.is_custom && html`<button class="btn" style="color:var(--danger)" onClick=${del}>Elimina esercizio</button>`}
      </aside></div>
      ${vd != null && html`<${Dialog} title="Link al video tutorial" onClose=${() => setVd(null)} onSubmit=${async () => { try { await send("PATCH", `/api/gym/exercises/${encodeURIComponent(id)}`, { video_url: vd.trim() }); setVd(null); notify("Link salvato"); } catch (err) { fail("Non salvato", err); } }}>
        <input class="field" placeholder="https://…" value=${vd} onInput=${(ev) => setVd(ev.target.value)} autoFocus />
        <div class="actions"><button type="button" class="btn" onClick=${() => setVd(null)}>Annulla</button><button class="btn primary">Salva</button></div><//>`}`; }}<//>`;
}
function Progress({ h }) {
  const rows = [...h.sessions].reverse(), { part, pager } = usePage(rows, 10);
  const pts = h.sessions.filter((s) => s.best_e1rm);
  return html`<${Panel} title="I tuoi progressi" right=${h.best && html`<span class="right">miglior 1RM stimato <b class="mono">${kg(h.best.e1rm)}</b> (${h.best.set}, ${short(h.best.date)})</span>`}>
    ${pts.length > 1 && html`<div class="chart-pad"><${Line} series=${[{ points: pts.map((s, k) => [k, s.best_e1rm]), color: "var(--accent)" }]} height=${200} xFmt=${(k) => (pts[Math.round(k)] ? short(pts[Math.round(k)].date) : "")} yFmt=${n1} unit=" kg" /></div>`}
    ${rows.length ? html`<div class="scroll"><table class="wide"><thead><tr><th>Data</th><th>Serie</th><th class="n">Volume</th><th class="n">1RM stim.</th></tr></thead>
      <tbody>${part.map((s) => html`<tr class="hov link" onClick=${() => go(`#/gym/history/${s.session_id}`)}><td>${short(s.date)}</td><td class="name small">${s.sets.map((x) => setDone(x) || "–").join(", ")}</td><td class="n">${n0(s.volume_kg)} kg</td><td class="n">${s.best_e1rm ? kg(s.best_e1rm) : "–"}</td></tr>`)}</tbody></table></div>${pager}`
      : html`<div class="empty">Non hai ancora fatto questo esercizio.</div>`}<//>`;
}

// records of the exercise: the bests, the best weight for each number of reps, and the days the weight went up
function Records({ r }) {
  if (!r || !r.best.length) return null;
  const val = (b) => (b.kind === "reps" ? `${b.value} rip.` : b.kind === "duration" ? dur(b.value) : kg(b.value));
  return html`<${Panel} title="Record">
    <div class="pad"><${Kv} wide items=${r.best.map((b) => [cap(b.label), html`${val(b)} <span class="muted small" style="font-weight:400">${b.set}, ${short(b.date)}</span>`])} /></div>
    ${r.weight_steps.length > 1 && html`<div class="scroll"><table class="wide"><thead><tr><th>Quando hai aumentato il peso</th><th>Serie</th><th class="n">Prima</th></tr></thead>
      <tbody>${r.weight_steps.slice(0, 12).map((x) => html`<tr class="hov link" onClick=${() => go(`#/gym/history/${x.session_id}`)}><td>${short(x.date)}</td><td class="name small">${x.set}</td><td class="n muted">${x.previous ? kg(x.previous) : "–"}</td></tr>`)}</tbody></table></div>`}
    ${r.rep_maxes.length > 1 && html`<div class="scroll"><table class="wide"><thead><tr><th>Ripetizioni</th><th class="n">Peso massimo</th><th class="n">Quando</th></tr></thead>
      <tbody>${r.rep_maxes.map((x) => html`<tr class="hov link" onClick=${() => go(`#/gym/history/${x.session_id}`)}><td class="mono">${x.reps}</td><td class="n">${kg(x.weight_kg)}</td><td class="n muted">${short(x.date)}</td></tr>`)}</tbody></table></div>`}<//>`;
}

// ---------- History ----------
export function History() {
  const r = useApi("/api/gym/sessions?limit=500");
  return html`<${PageHead} title="Palestra" tabs=${TABS} current="#/gym/history" /><${Wait} r=${r}>${({ sessions }) => html`<${HistoryList} list=${sessions} />`}<//>`;
}
function HistoryList({ list }) {
  const { part, pager } = usePage(list, 15);
  return html`<${Panel} title="Tutte le sessioni" right=${html`<span class="right">${list.length}</span>`}>${list.length ? html`<${SessionsTable} list=${part} />${pager}` : html`<div class="empty">Ancora nessun allenamento registrato.</div>`}<//>`;
}

// summary: sets grouped by block; in circuits in the order they were done
const sessionBlocks = (list) => { const out = []; for (const e of list) { const last = out[out.length - 1]; if (last && last.bi === e.block_index) last.ex.push(e); else out.push({ bi: e.block_index, kind: e.block_kind, name: e.block_name || "", ex: [e] }); } return out; };
const SetCells = ({ x }) => html`<td>${x.status === "done" ? setDone(x) || "✓" : x.status === "skipped" ? "saltata" : "–"}</td>
  <td class="n muted">${x.rest_taken_s != null ? dur(x.rest_taken_s) : ""}</td><td class="n muted">${x.hr_avg ? `${n0(x.hr_avg)}/${n0(x.hr_max)}` : ""}</td>`;
function ExerciseRows({ e, records }) {
  const rec = records?.find((x) => x.exercise_id === e.exercise_id); let n = 0;
  return html`<tbody>
    <tr class="grp"><td colspan="5"><a href="#/gym/exercises/${encodeURIComponent(e.exercise_id)}">${e.name}</a>${rec && html`<span class="tag acc" title=${(rec.labels || []).join(", ")}>🏆 ${rec.set} · ${(rec.labels || [])[0] || "record"}</span>`}<span class="muted mono" style="float:right">${e.volume_kg ? `${n0(e.volume_kg)} kg` : ""}</span></td></tr>
    ${e.sets.map((x) => html`<tr class=${x.status === "skipped" ? "muted" : ""}><td class="mono muted">${x.set_type === "warmup" ? "R" : ++n}</td><td>${setTarget(x)}</td><${SetCells} x=${x} /></tr>`)}</tbody>`;
}
function CircuitRows({ b, records }) {
  // first the sets done, in the order they were completed; then the others, round by round
  const all = b.ex.flatMap((e) => e.sets.map((x, j) => ({ e, x, j })));
  const done = all.filter((r) => r.x.status === "done" && r.x.completed_at).sort((a, c) => a.x.completed_at.localeCompare(c.x.completed_at));
  const rest = all.filter((r) => !done.includes(r)).sort((a, c) => a.j - c.j);
  const vol = b.ex.reduce((a, e) => a + (e.volume_kg || 0), 0);
  return html`<tbody>
    <tr class="grp"><td colspan="5">${b.ex.map((e, k) => { const rec = records?.find((x) => x.exercise_id === e.exercise_id);
      return html`${k ? " + " : ""}<a href="#/gym/exercises/${encodeURIComponent(e.exercise_id)}">${e.name}</a>${rec && html`<span class="tag acc" title=${(rec.labels || []).join(", ")}>🏆 ${rec.set} · ${(rec.labels || [])[0] || "record"}</span>`}`; })}
      <span class="muted mono" style="float:right">${vol ? `${n0(vol)} kg` : ""}</span></td></tr>
    ${[...done, ...rest].map((r, k) => html`<tr class=${r.x.status === "skipped" ? "muted" : ""}><td class="mono muted">${k + 1}</td><td><b>${r.e.name}</b> · ${setTarget(r.x)}</td><${SetCells} x=${r.x} /></tr>`)}</tbody>`;
}

export function Session({ params }) {
  const id = params[1];
  const r = useApi(`/api/gym/sessions/${id}`);
  return html`<a class="back" href="#/gym/history">← Storico</a><${Wait} r=${r}>${(s) => {
    if (s.status === "in_progress") { go("#/gym/session"); return null; }
    const toNew = async () => { try { await send("POST", `/api/gym/sessions/${id}/to-template`, { name: `${s.name} (${short(s.local_start)})` }); notify("Salvato come nuovo programma"); go("#/gym/templates"); } catch (e) { fail("Non salvato", e); } };
    const toTpl = async () => { if (!(await ask({ title: "Aggiornare il programma?", text: "Esercizi, serie, ripetizioni e pesi del programma diventano quelli di questa sessione.", ok: "Aggiorna" }))) return;
      try { await send("POST", `/api/gym/sessions/${id}/to-template`, { template_id: s.template_id }); notify("Programma aggiornato"); go("#/gym/templates"); } catch (e) { fail("Non aggiornato", e); } };
    const del = async () => { if (!(await ask({ title: "Eliminare questo allenamento?", ok: "Elimina", danger: true }))) return; try { await send("DELETE", `/api/gym/sessions/${id}`); notify("Allenamento eliminato"); go("#/gym/history"); } catch (e) { fail("Non eliminato", e); } };
    return html`<${PageHead} title=${s.name} sub="${cap(F.full.format(dateOf(s.local_start)))} alle ${s.local_start.slice(11, 16)} · ${hmS(s.duration_s)}${s.status === "discarded" ? " · scartato" : ""}" />
      <${Kv} wide items=${[["Serie fatte", `${s.sets_done}/${s.sets_total}`], s.sets_skipped && ["Saltate", s.sets_skipped], ["Volume", `${n0(s.volume_kg)} kg`], ["Fatica", s.rpe ? `${n0(s.rpe)}/10` : "–"], s.records?.length && ["Record", s.records.map((x) => x.name).join(", ")]]} />
      ${s.notes && html`<${Panel} title="Note" pad><p style="margin:0">${s.notes}</p><//>`}
      <${Panel} title="Esercizi" right=${html`<span class="right">${s.exercises.length}</span>`}><div class="scroll"><table class="sess">
        <thead><tr><th>#</th><th>Obiettivo</th><th>Fatto</th><th class="n">Recupero</th><th class="n">FC</th></tr></thead>
        ${sessionBlocks(s.exercises).map((b, bn) => [html`<tbody><tr class="blk"><td colspan="5">${b.name || `Blocco ${bn + 1}`}<span class="tag ${b.kind === "straight" ? "" : "acc"}">${kindLabel(b.kind)}</span></td></tr></tbody>`, isCircuit(b.kind) ? html`<${CircuitRows} b=${b} records=${s.records} />` : b.ex.map((e) => html`<${ExerciseRows} e=${e} records=${s.records} />`)])}</table></div><//>
      <div class="actions">${s.run_id && html`<a class="btn sm" href="#/run/${s.run_id}">Attività collegata (FC e zone)</a>`}
        <button class="btn sm" onClick=${toNew}>Salva come nuovo programma</button>${s.template_id && html`<button class="btn sm" onClick=${toTpl}>Aggiorna il programma</button>`}
        <button class="btn sm" style="color:var(--danger)" onClick=${del}>Elimina</button></div>`; }}<//>`;
}

// ---------- Measurements and photos ----------
export function Body() {
  const r = useApi("/api/gym/measurements"), mr = useApi("/api/gym/media", { auth: true });
  const [f, setF] = useState({ kind: "waist", value: "", ts: localInput() }), [hidden, setHidden] = useState([]);
  const add = async () => { const v = Number(String(f.value).replace(",", ".")); if (!v) return; try { await send("POST", "/api/gym/measurements", { kind: f.kind, value: v, ts: f.ts || null }); setF({ ...f, value: "" }); notify("Misura salvata"); } catch (e) { fail("Non salvata", e); } };
  return html`<${PageHead} title="Palestra" tabs=${TABS} current="#/gym/body" /><${Wait} r=${r}>${(m) => {
    const list = m.measurements.filter((x) => !hidden.includes(x.id)), byKind = new Map();
    for (const x of list) (byKind.get(x.kind) || byKind.set(x.kind, []).get(x.kind)).push(x);
    return html`<${Panel} title="Nuova misura"><form class="pad" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center" onSubmit=${(e) => { e.preventDefault(); add(); }}>
        <select class="field" value=${f.kind} onChange=${(e) => setF({ ...f, kind: e.target.value })}>${Object.entries(m.kinds).map(([k, [l, u]]) => html`<option value=${k}>${l} (${u})</option>`)}</select>
        <input class="field numin" style="width:100px" inputmode="decimal" placeholder="Valore" value=${f.value} onInput=${(e) => setF({ ...f, value: e.target.value })} required />
        <input class="field" type="datetime-local" value=${f.ts} onChange=${(e) => setF({ ...f, ts: e.target.value })} /><button class="btn primary">Salva</button>
        <span class="note">Peso e composizione corporea della bilancia sono anche in <a href="#/data">Altri dati</a>.</span></form><//>
      ${byKind.size > 0 && html`<${Kv} wide items=${[...byKind].map(([k, l]) => { const d = l[1] ? l[0].value - l[1].value : 0; return [l[0].label, html`${n1(l[0].value)} <small class="muted">${l[0].unit}</small>${d ? html` <small class="muted">${d > 0 ? "+" : "−"}${n1(Math.abs(d))}</small>` : ""}`]; })} />`}
      <div class="cols"><div class="stack"><${Media} r=${mr} /></div>
        <aside class="side"><${MeasureList} list=${list} onDel=${(x) => later(`${x.label} eliminata`, { apply: () => setHidden((h) => [...h, x.id]), revert: () => setHidden((h) => h.filter((y) => y !== x.id)), commit: () => authFetch(`/api/gym/measurements/${x.id}`, { method: "DELETE" }) })} /></aside></div>`; }}<//>`;
}
function MeasureList({ list, onDel }) {
  const { part, pager } = usePage(list, 10);
  return html`<${Panel} title="Tutte le misure" right=${html`<span class="right">${list.length}</span>`}>${list.length ? html`<table><tbody>${part.map((x) => html`<tr class="hov" key=${x.id}><td>${short(x.local_time)}</td><td>${x.label}</td><td class="n"><b>${n1(x.value)}</b> ${x.unit}</td>
    <td class="acts"><${IconBtn} icon="trash" kind="danger" tip="Elimina" onClick=${() => onDel(x)} /></td></tr>`)}</tbody></table>${pager}` : html`<div class="empty">Nessuna misura.</div>`}<//>`;
}
// photos are loaded with the token, as blobs: they are never public files
const blobs = new Map();
const blobUrl = async (id) => blobs.get(id) || blobs.set(id, URL.createObjectURL(await (await authFetch(`/api/gym/media/${id}/file`)).blob())).get(id);
function MediaThumb({ x }) {
  const [u, setU] = useState(blobs.get(x.id) || null);
  useEffect(() => { if (x.kind === "photo" && !u) blobUrl(x.id).then(setU).catch(() => {}); }, [x.id]);
  return u ? html`<img src=${u} alt="" />` : html`<span class="media-ph">${x.kind === "video" ? "▶" : "…"}</span>`;
}
function Media({ r }) {
  const [sel, setSel] = useState([]), [urls, setUrls] = useState([]);
  const media = r.data?.media || [];
  const { part, pager } = usePage(media, 12);
  useEffect(() => { Promise.all(sel.map(blobUrl)).then(setUrls).catch(() => {}); }, [sel.join(",")]);
  const upload = async (e) => {
    const file = e.target.files[0]; e.target.value = ""; if (!file) return;
    const tag = await ask({ title: "Che foto è?", text: "Scrivi fronte, lato o retro (facoltativo).", input: true, ok: "Carica" });
    const fd = new FormData(); fd.append("file", file); fd.append("tag", tag || "");
    try { await authFetch("/api/gym/media", { method: "POST", body: fd }); invalidate(); notify("Caricata"); } catch (err) { fail("Caricamento non riuscito", err); }
  };
  const click = async (x) => { if (x.kind === "video") { window.open(await blobUrl(x.id), "_blank"); return; } setSel(sel.includes(x.id) ? sel.filter((y) => y !== x.id) : [...sel.slice(-1), x.id]); };
  const del = async () => { if (!(await ask({ title: `Eliminare ${sel.length === 1 ? "la foto selezionata" : "le foto selezionate"}?`, ok: "Elimina", danger: true }))) return;
    try { for (const p of sel) await authFetch(`/api/gym/media/${p}`, { method: "DELETE" }); setSel([]); invalidate(); notify("Eliminate"); } catch (e) { fail("Non eliminate", e); } };
  return html`<${Panel} title="Foto e video di progresso" right=${html`<label class="btn sm" style="margin-left:auto"><${Icon} name="plus" size=${13} /> Aggiungi<input type="file" accept="image/*,video/*" hidden onChange=${upload} /></label>`}>
    <p class="note" style="padding:10px 12px 0">Restano solo sul tuo server e si vedono solo con il token. Seleziona due foto per confrontarle.</p>
    ${r.error ? html`<div class="empty">${r.error.message}</div>` : !r.data ? html`<div class="empty">Caricamento…</div>` : media.length ? html`<div class="photo-grid">${part.map((x) => html`<button class="photo ${sel.includes(x.id) ? "on" : ""}" onClick=${() => click(x)}><${MediaThumb} x=${x} /><small>${short(x.local_time || x.ts)}${x.tag ? ` · ${x.tag}` : ""}</small></button>`)}</div>${pager}`
      : html`<div class="empty">Nessuna foto.</div>`}
    ${sel.length > 0 && html`<div class="compare">${urls.map((u) => html`<figure><img src=${u} alt="" /></figure>`)}</div>
      <div class="actions" style="padding:0 12px 12px"><button class="btn sm" style="color:var(--danger)" onClick=${del}>Elimina ${sel.length === 1 ? "la foto selezionata" : "le foto selezionate"}</button></div>`}<//>`;
}
