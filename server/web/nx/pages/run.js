// Detail of a run or another activity: main data, map, charts, splits, zones, technique, metrics.
import { html, signal, useState, useEffect, useRef, ls, ss, hrMaxPref, zoneScale, dateOf, cap, n0, n1, F, dur, pace, km, useApi, appConfig, go, send, notify, fail, ask,
  PageHead, Panel, Line, Meter, Kv, Wait, IconBtn, Seg } from "../lib.js";
import { actType, isRun, DIST_LABEL, ZONES, zoneTimes, SCORE, DYNAMICS, RANK } from "../acts.js";

const EXTRA = [["vo2_max", "VO2max", "ml/kg/min", n1], ["sweat_loss_ml", "Sudore perso", "ml", n0], ["max_cadence", "Cadenza max", "spm", n0],
  ["max_speed_mps", "Passo più veloce", "/km", (v) => pace(1000 / v)], ["min_hr", "FC minima", "bpm", n0], ["resting_hr_bpm", "FC a riposo", "bpm", n0],
  ["aerobic_threshold_bpm", "Soglia aerobica", "bpm", n0], ["anaerobic_threshold_bpm", "Soglia anaerobica", "bpm", n0], ["altitude_loss_m", "Dislivello negativo", "m", n0],
  ["max_altitude_m", "Quota massima", "m", n0], ["min_altitude_m", "Quota minima", "m", n0], ["incline_distance_m", "Tratti in salita", "m", n0],
  ["decline_distance_m", "Tratti in discesa", "m", n0], ["mean_power_w", "Potenza media", "W", n0], ["max_power_w", "Potenza max", "W", n0]];

// intervals and recoveries, like the «Intervals» table of Samsung Health
const KIND = { work: "Ripetuta", recovery: "Recupero", warmup: "Riscaldamento", extra: "Extra" };
function IntervalsPanel({ iv }) {
  const [f, setF] = useState("all");
  const rows = iv.items.filter((r) => f === "all" || (f === "work") === (r.kind === "work"));
  const reps = iv.items.filter((r) => r.kind === "work" && r.pace_s_per_km);
  const best = reps.length ? Math.min(...reps.map((r) => r.pace_s_per_km)) : null;
  const mean = (k) => { const v = reps.map((r) => r[k]).filter(Boolean); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
  const repTime = reps.reduce((a, r) => a + r.duration_s, 0), repDist = reps.reduce((a, r) => a + r.distance_m, 0);
  return html`<${Panel} title="Ripetute" right=${html`<div style="margin-left:auto"><${Seg} tiny value=${f} onChange=${setF} label="Mostra"
      options=${[["all", "Tutto"], ["work", "Ripetute"], ["rest", "Recuperi"]]} /></div>`}>
    <table><thead><tr><th></th><th>Tipo</th><th class="n">Durata</th><th class="n">Distanza</th><th class="n">Ritmo</th><th class="n">FC</th><th class="n">Cadenza</th></tr></thead><tbody>
      ${rows.map((r) => html`<tr class=${r.kind === "work" ? "" : "muted"}><td class="mono">${r.rep || ""}</td>
        <td>${KIND[r.kind] || r.kind}${r.kind === "work" && reps.length > 1 && r.pace_s_per_km === best ? html`<span class="tag acc">migliore</span>` : ""}</td>
        <td class="n">${dur(r.duration_s)}</td><td class="n">${r.distance_m != null ? `${km(r.distance_m)} km` : "–"}</td>
        <td class="n">${r.kind === "work" ? html`<b>${pace(r.pace_s_per_km)}</b>` : pace(r.pace_s_per_km)}</td>
        <td class="n">${r.avg_hr ? n0(r.avg_hr) : "–"}</td><td class="n">${r.avg_cadence ? n0(r.avg_cadence) : "–"}</td></tr>`)}</tbody></table>
    <div class="foot"><span>${reps.length} ripetute · passo medio <b>${repDist ? pace((repTime * 1000) / repDist) : "–"}</b> /km · FC ${mean("avg_hr") ? n0(mean("avg_hr")) : "–"} · cadenza ${mean("avg_cadence") ? n0(mean("avg_cadence")) : "–"}</span>
      <span style="margin-left:auto">${iv.source === "samsung" ? "da Samsung Health" : "riconosciute dalla velocità · esatte dopo l'import dell'export di Samsung Health"}</span></div><//>`;
}

function RouteMap({ route }) {
  const ref = useRef();
  useEffect(() => {
    if (!window.L || !ref.current) return;
    const map = L.map(ref.current, { scrollWheelZoom: false });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap" }).addTo(map);
    const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#c4500a";
    const line = L.polyline(route, { color: accent, weight: 4 }).addTo(map);
    L.circleMarker(route[0], { radius: 6, color: "#2b8a3e", fillOpacity: 1 }).addTo(map);
    L.circleMarker(route[route.length - 1], { radius: 6, color: "#b42318", fillOpacity: 1 }).addTo(map);
    map.fitBounds(line.getBounds(), { padding: [20, 20] });
    return () => map.remove();
  }, [route]);
  return html`<div ref=${ref} class="map"></div>`;
}

export function Run({ params }) {
  const id = Number(params[1]);
  const fromRuns = ss.get("lastList", "") === "#/runs";
  const r = useApi([`/api/runs/${id}`, fromRuns ? "/api/runs?limit=2000" : "/api/activities"]);
  const [cfg, setCfg] = useState(null);
  useEffect(() => { appConfig().then(setCfg); }, []);
  return html`<${Wait} r=${r}>${([d, list]) => {
    const ids = (list.runs || list.activities).map((x) => x.id), i = ids.indexOf(d.id), newer = ids[i - 1], older = ids[i + 1];
    const zs = zoneScale(cfg), max = zs.max;
    const t = actType(d.exercise_type), run = isRun(d.exercise_type);
    const title = d.title || (d.exercise_type === "treadmill" ? "Corsa su tapis roulant" : t.label);
    const zt = d.hr.length ? zoneTimes(d.hr, max, zs.rest) : null, ztTot = zt ? zt.reduce((a, b) => a + b, 0) || 1 : 1;
    const minSpeed = run ? 1.2 : 0.4, pc = d.speed.filter(([, v]) => v > minSpeed).map(([x, v]) => [x, 1000 / v]);
    const full = d.splits.filter((s) => s.distance_m >= 999), best = Math.min(...(full.length ? full : d.splits).map((s) => s.pace_s_per_km));
    const dyn = Object.keys(DYNAMICS).filter((k) => d.dynamics?.[k]);
    const extra = EXTRA.filter(([k]) => d.extra_metrics?.[k] != null);
    const rename = async () => { const n = await ask({ title: "Rinomina", input: true, value: d.title || "", placeholder: title, ok: "Salva" }); if (n !== "" && n != null) { try { await send("PATCH", `/api/activities/${d.id}`, { title: n }); notify("Titolo aggiornato"); } catch (e) { fail("Non salvato", e); } } };
    const back = fromRuns ? ["#/runs", "← Corse"] : ["#/activities", "← Attività"];
    return html`<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><a class="back" href=${back[0]}>${back[1]}</a><span style="flex:1"></span>
        <button class="btn sm" disabled=${!older} onClick=${() => go(`#/run/${older}`)}>‹ Precedente</button><button class="btn sm" disabled=${!newer} onClick=${() => go(`#/run/${newer}`)}>Successiva ›</button></div>
      <${PageHead} title=${html`${title}${d.auto_detected ? html`<span class="tag">automatica</span>` : ""}`} right=${html`<${IconBtn} icon="edit" tip="Rinomina" onClick=${rename} />`}
        sub="${cap(F.full.format(dateOf(d.local_start)))} alle ${d.local_start.slice(11, 16)} · fonte: ${d.sources.join(", ")}" />
      <${Kv} wide items=${[d.distance_m && ["Distanza", `${km(d.distance_m)} km`], ["Durata", dur(d.duration_s)], d.distance_m && run && ["Passo medio", `${pace(d.pace_s_per_km)} /km`],
        ["FC media", d.avg_hr ? `${n0(d.avg_hr)} bpm` : "–"], d.max_hr && ["FC max", `${n0(d.max_hr)} bpm`], d.avg_cadence && ["Cadenza", `${n0(d.avg_cadence)} spm`],
        d.elevation_gain_m >= 1 && ["Dislivello", `+${n0(d.elevation_gain_m)} m`], d.calories && ["Calorie", `${n0(d.calories)} kcal`], d.steps && ["Passi", n0(d.steps)]]} />
      ${d.gym_session && html`<${Panel} title=${`Allenamento in palestra: ${d.gym_session.name}`} right=${html`<a class="btn sm" style="margin-left:auto" href="#/gym/history/${d.gym_session.id}">Apri nella Palestra</a>`}>
        <${Kv} style="margin:12px" items=${[["Serie", d.gym_session.sets_done], ["Volume", `${n0(d.gym_session.volume_kg)} kg`]]} /><//>`}
      <div class="cols"><div class="stack">
        ${d.intervals && html`<${IntervalsPanel} iv=${d.intervals} />`}
        ${d.route.length > 0 && html`<${Panel} title="Percorso"><${RouteMap} route=${d.route} /><//>`}
        ${(d.hr.length || pc.length) && html`<${Panel} title="Andamento" right=${html`<span class="right">passa col mouse per leggere i valori</span>`}><div class="chart-pad" style="display:grid;gap:10px">
          ${d.hr.length > 1 && html`<div><div class="lab-up">Frequenza cardiaca · bande delle zone</div><${Line} series=${[{ points: d.hr, color: "var(--z5)" }]} height=${170} xFmt=${dur} unit=" bpm" yMin=${zs.bpm(0.45)} yMax=${max}
            bands=${ZONES.map((z) => ({ from: zs.bpm(z.from), to: zs.bpm(Math.min(z.to, 1)), color: z.color }))} /></div>`}
          ${pc.length > 1 && html`<div><div class="lab-up">Passo · più in alto è più veloce</div><${Line} series=${[{ points: pc, color: "var(--accent)" }]} height=${150} xFmt=${dur} yFmt=${pace} unit=" /km" reverse /></div>`}
          ${d.elevation.length > 1 && html`<div><div class="lab-up">Altitudine</div><${Line} series=${[{ points: d.elevation, color: "var(--muted)" }]} height=${110} xFmt=${dur} unit=" m" area /></div>`}
          ${d.cadence?.length > 1 && html`<div><div class="lab-up">Cadenza</div><${Line} series=${[{ points: d.cadence.filter((p) => p[1] > 0), color: "var(--z2)" }]} height=${110} xFmt=${dur} unit=" spm" /></div>`}
        </div><//>`}
        ${d.splits.length > 0 && !d.intervals && html`<${Panel} title="Splits" right=${html`<span class="right">passo per km, il migliore evidenziato</span>`}><div class="pad"><div class="hbars">
          ${d.splits.map((s) => html`<div class="hbar" style="grid-template-columns:48px 1fr 90px"><span class="lab mono">${s.distance_m < 999 ? n1(s.distance_m / 1000) : s.km}</span>
            <span class="track"><span style="width:${Math.max(8, 100 - ((s.pace_s_per_km - best) / best) * 300)}%;background:${s.pace_s_per_km === best ? "var(--accent)" : "color-mix(in srgb, var(--accent) 45%, var(--rule))"}"></span></span>
            <span class="v">${pace(s.pace_s_per_km)} /km</span></div>`)}</div></div><//>`}
        ${dyn.length > 0 && html`<${Panel} title="Tecnica di corsa" right=${html`<span class="right">dai sensori dell'orologio</span>`}><div class="dyn-grid">
          ${dyn.map((k) => { const def = DYNAMICS[k], x = d.dynamics[k], sc = SCORE[x.overall_score], ratio = (x.score_ratio || []).slice(0, 3); return html`<div class="dyn">
            <div class="dyn-head"><b>${def.label}</b>${sc && html`<span class="tag" style="color:${sc.color};border-color:${sc.color}">${sc.label}</span>`}</div>
            <div class="dyn-val mono">${x.mean != null ? def.fmt(def.value(x.mean)) : "–"}<small> ${def.unit}</small></div>
            ${ratio.length === 3 && html`<div class="ratio" title=${ratio.map((v, j) => `${SCORE[j].label}: ${Math.round(v)}%`).join(" · ")}>${ratio.map((v, j) => html`<span style="width:${v}%;background:${SCORE[j].color}"></span>`)}</div>`}
            <div class="muted small">${def.hint}</div>
            ${x.samples?.length > 1 && html`<${Line} series=${[{ points: x.samples.map(([a, v]) => [a, def.value(v)]), color: sc?.color || "var(--muted)" }]} height=${80} xFmt=${dur} yFmt=${(v) => def.fmt(v)} unit=" ${def.unit}" />`}</div>`; })}</div><//>`}
      </div><aside class="side">
        ${zt && html`<${Panel} title="Tempo nelle zone" right=${html`<label class="right" style="display:flex;gap:6px;align-items:center">FC max <input class="field numin" type="number" min="120" max="230" value=${max} style="width:64px"
            onChange=${(e) => { hrMaxPref.value = Number(e.target.value) || 0; }} /></label>`}>
          <div class="meters">${ZONES.map((z, j) => html`<${Meter} label=${html`<b>${z.name}</b> <span class="muted">${z.label}</span>`} value=${zt[j]} max=${ztTot} color=${z.color} cols="110px 1fr auto" text=${html`<b>${dur(zt[j])}</b> ${n0((zt[j] / ztTot) * 100)}%`} />`)}</div>
          <div class="foot"><span>Z2 ${n0(zs.bpm(0.6))}–${n0(zs.bpm(0.7))} bpm${zs.rest ? ` · Karvonen, FC a riposo ${n0(zs.rest)}` : ""} · cambiando la FC max si ricalcolano zone e bande</span></div><//>`}
        ${d.best_efforts.length > 0 && html`<${Panel} title="Migliori tempi in questa corsa"><table><tbody>${d.best_efforts.map((e) => html`<tr><td>${DIST_LABEL[e.distance_m] || `${e.distance_m} m`}</td><td class="n"><b>${dur(e.time_s)}</b></td>
          <td class="n muted">${e.estimated ? "stimato" : `${pace((e.time_s * 1000) / e.distance_m)} /km`}</td><td class="n">${RANK[e.rank] ? html`<span class="tag ${e.rank === 1 ? "acc" : ""}">${RANK[e.rank]}</span>` : ""}</td></tr>`)}</tbody></table><//>`}
        ${extra.length > 0 && html`<${Panel} title="Altre metriche"><table><tbody>${extra.map(([k, l, u, f]) => html`<tr><td>${l}</td><td class="n"><b>${f(d.extra_metrics[k])}</b> <span class="muted">${u}</span></td></tr>`)}</tbody></table><//>`}
      </aside></div>`; }}<//>`;
}
