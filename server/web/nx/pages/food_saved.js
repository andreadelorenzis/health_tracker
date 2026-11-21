// Pasti → I miei pasti: pasti salvati, alimenti e integratori del catalogo, registrazione con un tocco.
import { html, useState, useEffect, n0, n1, cap, send, authFetch, notify, fail, later, PageHead, Panel, Seg, Dialog, IconBtn, Loading, usePage, go } from "../lib.js";
import { MACROS, LABEL, MEAL_TYPES, fmtK, sumVals, qty, cleanItem, draftItem, catalog, loadFood, logDialog, logAndReport, logCatalog, AddItems, ItemsTable, FoodOverlays } from "./food_common.js";
import { useApi } from "../lib.js";
import { TABS } from "./food.js";

const SUB = [["meals", "Pasti salvati"], ["foods", "Alimenti"], ["supplements", "Integratori"]];

function SavedEditor({ initial, onClose }) {
  const [ed, setEd] = useState(() => ({ name: initial?.name || "", meal_type: initial?.meal_type || "", items: (initial?.items || []).map(draftItem) }));
  const save = async () => {
    if (!ed.name.trim()) { notify("Dai un nome al pasto", true); return; }
    if (!ed.items.length) { notify("Aggiungi almeno un alimento", true); return; }
    const body = { name: ed.name.trim(), meal_type: ed.meal_type || null, items: ed.items.map(cleanItem) };
    try { if (initial) await send("PATCH", `/api/food/saved/${initial.id}`, body); else await send("POST", "/api/food/saved", body); notify(`«${body.name}» salvato`); onClose(); }
    catch (e) { fail("Salvataggio non riuscito", e); }
  };
  return html`<div class="draft" style="margin:12px">
    <b>${initial ? `Modifica «${initial.name}»` : "Nuovo pasto salvato"}</b>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><input class="field" style="flex:1;min-width:200px" placeholder="Nome (es. Colazione solita)" maxlength="120" value=${ed.name} onInput=${(e) => setEd({ ...ed, name: e.target.value })} autoFocus />
      <select class="field" value=${ed.meal_type} onChange=${(e) => setEd({ ...ed, meal_type: e.target.value })}><option value="">(nessun tipo)</option>${MEAL_TYPES.map((x) => html`<option value=${x}>${x}</option>`)}</select></div>
    ${ed.items.length ? html`<${ItemsTable} items=${ed.items} onChange=${(items) => setEd({ ...ed, items })} macros=${["calories", "protein", "carbs", "fat"]} />`
      : html`<p class="note">Aggiungi gli alimenti qui sotto: cercali uno alla volta o descrivili con una frase.</p>`}
    <${AddItems} onAdd=${(items) => setEd((x) => ({ ...x, items: [...x.items, ...items] }))} />
    <div class="actions"><button type="button" class="btn" onClick=${onClose}>Annulla</button><button type="button" class="btn primary" onClick=${save}>Salva</button></div></div>`;
}

function SavedMeals() {
  const r = useApi("/api/food/saved");
  const [editing, setEditing] = useState(null);      // null, "new" o id
  const [hidden, setHidden] = useState([]);           // eliminati in attesa di conferma
  const list = (r.data?.meals || []).filter((m) => !hidden.includes(m.id));
  const { part, pager } = usePage(list, 15, ["‹ Precedenti", "Successivi ›"]);
  const current = editing && editing !== "new" ? list.find((m) => m.id === editing) : null;
  const log = async (m) => {
    const where = await logDialog({ title: `Registra «${m.name}»`, mealType: m.meal_type, factor: true, items: m.items });
    if (where) { try { await logAndReport(`/api/food/saved/${m.id}/apply`, where, m.name); } catch (e) { fail("Registrazione non riuscita", e); } }
  };
  const del = (m) => later(`«${m.name}» eliminato`, { apply: () => setHidden((h) => [...h, m.id]), revert: () => setHidden((h) => h.filter((x) => x !== m.id)), commit: () => authFetch(`/api/food/saved/${m.id}`, { method: "DELETE" }) });
  return html`<${Panel} title="Pasti salvati" right=${html`<span class="right">${list.length}</span><button class="btn primary sm" disabled=${!!editing} onClick=${() => setEditing("new")}>+ Aggiungi</button>`}>
    ${editing && html`<${SavedEditor} key=${editing} initial=${current} onClose=${() => setEditing(null)} />`}
    ${!r.data ? html`<div class="empty">Caricamento…</div>` : list.length ? html`<div class="scroll"><table class="wide">
      <thead><tr><th>Pasto</th><th>Tipo</th><th class="n">kcal</th><th class="n">P</th><th class="n">C</th><th class="n">G</th><th class="n">F</th><th class="n">Usato</th><th></th></tr></thead>
      <tbody>${part.map((m) => html`<tr class="hov" key=${m.id}>
        <td class="name"><b>${m.name}</b><span class="saved-items">${m.items.map((i) => `${i.name} ${qty(i.amount, i.unit)}`).join(" · ")}</span></td>
        <td>${m.meal_type || html`<span class="muted">–</span>`}</td>${MACROS.map((k) => html`<td class="n">${fmtK(k, m.totals[k])}</td>`)}<td class="n">${m.use_count || 0}×</td>
        <td class="acts"><${IconBtn} icon="log" kind="go" tip="Registra" onClick=${() => log(m)} /><${IconBtn} icon="edit" tip="Modifica" onClick=${() => setEditing(m.id)} />
          <${IconBtn} icon="trash" kind="danger" tip="Elimina" onClick=${() => del(m)} /></td></tr>`)}</tbody></table></div>${pager}`
      : html`<div class="empty">Nessun pasto salvato. Creane uno con <b>+ Aggiungi</b>, oppure salva un pasto del Registro con la stella.</div>`}<//>`;
}

function CatalogDialog({ kind, item, onClose }) {
  const supp = kind === "supplement";
  const [f, setF] = useState(() => ({ name: item?.name || "", aliases: item?.aliases || "", default_unit: item?.default_unit || (supp ? "capsule" : "g"), default_amount: item?.default_amount || "", notes: item?.notes || "",
    ...Object.fromEntries(MACROS.map((m) => [`${m}_100g`, item?.[`${m}_100g`] || ""])) }));
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    const data = { ...f, kind, default_amount: Number(f.default_amount) || 0, ...Object.fromEntries(MACROS.map((m) => [`${m}_100g`, Number(f[`${m}_100g`]) || 0])) };
    try { if (item) await send("PATCH", `/api/food/catalog/${item.id}`, data); else await send("POST", "/api/food/catalog", data); notify(`${data.name} salvato`); onClose(); }
    catch (e) { fail("Non salvato", e); }
  };
  return html`<${Dialog} wide title=${item ? `Modifica «${item.name}»` : supp ? "Nuovo integratore" : "Nuovo alimento"} onClose=${onClose} onSubmit=${save}>
    <label>Nome <input class="field" required maxlength="200" value=${f.name} onInput=${set("name")} placeholder=${supp ? "es. Omega 3" : "es. Pane integrale del forno"} autoFocus /></label>
    <label>Alias <input class="field" value=${f.aliases} onInput=${set("aliases")} placeholder="altri nomi, separati da virgola" /></label>
    <div class="f2"><label>Unità <input class="field" required value=${f.default_unit} onInput=${set("default_unit")} placeholder="g, mg, capsule, UI…" /></label>
      <label>${supp ? "Dose fissa" : "Porzione abituale"} <input class="field" type="number" step="any" min="0" value=${f.default_amount} onInput=${set("default_amount")} placeholder=${supp ? "es. 2" : "es. 50"} /></label></div>
    <div><div class="lab-up">Valori per 100 g</div><div class="f5">${MACROS.map((m) => html`<label>${LABEL[m]}<input class="field numin" style="width:100%" type="number" step="any" min="0" value=${f[`${m}_100g`]} onInput=${set(`${m}_100g`)} /></label>`)}</div></div>
    <label>Note <input class="field" value=${f.notes} onInput=${set("notes")} placeholder="conversioni, es. 1 capsula ≈ 1 g" /></label>
    <p class="note">${supp ? "Nome, unità e dose restano fissi: ogni registrazione usa la stessa dose. Per le capsule scrivi nelle note quanto pesa una unità («1 capsula ≈ 1 g»)." : "L'IA dei pasti cerca qui prima che nel database. Nelle note «1 pz ≈ 118 g» fa capire quanto pesa un pezzo."}</p>
    <div class="actions"><button type="button" class="btn" onClick=${onClose}>Annulla</button><button class="btn primary">Salva</button></div><//>`;
}

function CatalogTable({ kind }) {
  const supp = kind === "supplement";
  const [dlg, setDlg] = useState(null), [hidden, setHidden] = useState([]);
  const list = (catalog.value?.items || []).filter((c) => (supp ? c.kind === "supplement" : c.kind !== "supplement") && !hidden.includes(c.id));
  const { part, pager } = usePage(list, 15, ["‹ Precedenti", "Successivi ›"]);
  const del = (c) => later(`${c.name} eliminato`, { apply: () => setHidden((h) => [...h, c.id]), revert: () => setHidden((h) => h.filter((x) => x !== c.id)), commit: () => authFetch(`/api/food/catalog/${c.id}`, { method: "DELETE" }) });
  return html`<${Panel} title=${supp ? "Integratori" : "Alimenti abituali"} right=${html`<span class="right">${list.length}</span><button class="btn primary sm" onClick=${() => setDlg({ item: null })}>+ Aggiungi</button>`}>
    <p class="note" style="padding:10px 12px 0">${supp ? "Ogni integratore ha nome, unità e dose fissi: registrandolo (qui, dal Registro o con l'assistente) si usa sempre la stessa dose, così le analisi restano coerenti. L'IA dei pasti li cerca per primi." : "Alimenti che mangi spesso, con i valori giusti per 100 g: l'IA dei pasti li cerca prima del database, e li registri con un tocco."}</p>
    ${list.length ? html`<div class="scroll"><table class=${supp ? "" : "wide"}>
      <thead><tr><th>Nome</th><th class="n">${supp ? "Dose" : "Porzione"}</th>${!supp && html`<th class="n">kcal</th><th class="n">P</th><th class="n">C</th><th class="n">G</th><th class="n">F</th>`}<th></th></tr></thead>
      <tbody>${part.map((c) => html`<tr class="hov" key=${c.id}>
        <td class="name"><b>${c.name}</b>${(c.aliases || c.notes) && html`<span class="sub">${[c.aliases, c.notes].filter(Boolean).join(" · ")}</span>`}</td>
        <td class="n">${c.default_amount ? qty(c.default_amount, c.default_unit) : html`<span class="muted">${c.default_unit}</span>`}</td>
        ${!supp && MACROS.map((m) => html`<td class="n">${fmtK(m, c[`${m}_100g`])}</td>`)}
        <td class="acts"><${IconBtn} icon="log" kind="go" tip="Registra" onClick=${() => logCatalog(c)} /><${IconBtn} icon="edit" tip="Modifica" onClick=${() => setDlg({ item: c })} />
          <${IconBtn} icon="trash" kind="danger" tip="Elimina" onClick=${() => del(c)} /></td></tr>`)}</tbody></table></div>${pager}
      ${!supp && html`<div class="hintline">Valori per 100 g. La porzione è quella proposta quando registri con un tocco.</div>`}`
      : html`<div class="empty">Ancora nessuno: aggiungilo con <b>+ Aggiungi</b>.</div>`}
    ${dlg && html`<${CatalogDialog} kind=${kind} item=${dlg.item} onClose=${() => setDlg(null)} />`}<//>`;
}

export function Saved({ params }) {
  useEffect(() => { loadFood().catch((e) => fail("Pasti non caricati", e)); }, []);
  const tab = SUB.some(([k]) => k === params[1]) ? params[1] : "meals";
  return html`<${PageHead} title="Pasti" tabs=${TABS} current="#/food/saved" sub="Pasti, alimenti e integratori che ripeti spesso: si registrano con un tocco, senza IA, scegliendo pasto e giorno. L'assistente li può usare allo stesso modo." />
    <div><${Seg} value=${tab} onChange=${(v) => go(`#/food/saved/${v}`)} label="Elenco" options=${SUB} /></div>
    ${tab === "meals" ? html`<${SavedMeals} />` : !catalog.value ? html`<${Loading} />` : html`<${CatalogTable} kind=${tab === "supplements" ? "supplement" : "food"} key=${tab} />`}
    <${FoodOverlays} />`;
}
