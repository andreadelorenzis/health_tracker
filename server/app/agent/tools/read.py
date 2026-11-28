"""Tool di lettura: nessun effetto collaterale, eseguiti senza conferma."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlmodel import Session, SQLModel

from ... import activities, config, food
from ...food import service as meals
from .. import sql_guard
from .registry import ToolError, tool


class NoArgs(BaseModel):
    pass


@tool("read")
def now(session: Session, args: NoArgs):
    """Data e ora locali correnti, con giorno della settimana e fuso orario."""
    n = datetime.now(config.LOCAL_TZ)
    return {"now": n.isoformat(timespec="minutes"), "weekday": n.strftime("%A"), "timezone": str(config.LOCAL_TZ)}


# ---------- SQL generico ----------

TABLE_NOTES = {
    "run": "Un'attività (corse, camminate, ogni allenamento). exercise_type: running|treadmill|walking|hiking|"
           "cycling|swimming|strength|yoga|elliptical|other. Corse = running o treadmill. distance_m in metri, "
           "duration_s in secondi (tempo attivo), avg_hr/max_hr in bpm, avg_cadence passi/min. "
           "Escludi sempre le sessioni annullate: aggiungi duration_s >= 60.",
    "runsource": "Da quale fonte è arrivata ogni attività (samsung_health, samsung_export, manual...).",
    "hrsample": "Campioni di frequenza cardiaca (bpm) durante un'attività. Molte righe: aggrega sempre.",
    "speedsample": "Campioni di velocità (m/s) durante un'attività. Molte righe: aggrega sempre.",
    "cadencesample": "Campioni di cadenza (spm, passi al minuto) durante un'attività. Molte righe: aggrega sempre.",
    "runextra": "Metriche in più di un'attività (run_id), colonna data in JSON: data.metrics (vo2_max, sweat_loss_ml, "
                "max_cadence, max_speed_mps, min_hr, soglie aerobic/anaerobic_threshold_bpm, resting_hr_bpm, quote...) e "
                "data.dynamics (tecnica di corsa: asymmetry, regularity, stiffness N/m, undulation m, "
                "effective_contact_time ms, effective_flight_time ms, ognuna con overall_score 0-2 e samples). "
                "Usa json_extract(data, '$.metrics.vo2_max'). La media della tecnica di corsa è più comoda con get_activity.",
    "routepoint": "Punti GPS dell'attività. Molte righe: aggrega sempre.",
    "besteffort": "Miglior tempo (time_s) su distanze standard (distance_m: 400, 1000, 5000, 10000, 21097...) "
                  "dentro una corsa. estimated=1 se stimato dal passo medio.",
    "meal": "Un pasto. meal_type: colazione|spuntino mattina|pranzo|spuntino pomeriggio|cena|spuntino sera. raw_text = frase originale.",
    "mealitem": "Voci di un pasto. kind: food|supplement. amount+unit come detto dall'utente, amount_g grammi "
                "usati nei calcoli. base_*_100g valori per 100 g; calories/protein/carbs/fat/fiber valori finali.",
    "catalogitem": "Catalogo personale (integratori e alimenti abituali), valori per 100 g.",
    "sleepsession": "Un sonno (notte o pisolino, is_nap). duration_min = minuti dormiti; awake/light/deep/rem_min "
                    "minuti per fase; score 0-100; efficiency in %. La notte si attribuisce al giorno di end_time.",
    "sleepstage": "Fasi di un sonno (stage: awake|light|deep|rem), con inizio e fine.",
    "metric": "Metriche di salute: una riga per valore (metric, ts, value). Nomi e unità: tool list_metrics. "
              "Per le metriche giornaliere (steps, floors, active_calories, energy_score...) ts è la mezzanotte del "
              "giorno LOCALE: usa date(ts) senza offset. heart_rate e movement hanno moltissime righe: aggrega.",
    "workoutsession": "Allenamenti in palestra: status (in_progress|completed|discarded), started_at, ended_at, rpe, run_id "
                      "(attività collegata).",
    "sessionexercise": "Esercizi di una sessione (session_id, position, exercise_id, block_kind).",
    "sessionset": "Serie di un esercizio della sessione: status (planned|done|skipped), set_type, target_* (obiettivo), "
                  "reps, weight_kg, duration_s (fatto), hr_avg/hr_max. Volume = reps × weight_kg delle serie done non warmup.",
    "exercise": "Libreria esercizi: id, name_it, name_en, primary_muscles (inglese, separati da virgola), equipment.",
    "workouttemplate": "Workout salvati (blueprint): name, data (JSON con i blocchi), archived.",
    "bodymeasurement": "Misure corporee: kind (weight, waist, chest...), value, unit, ts.",
    "rawrecord": "Righe originali dei dataset di Samsung Health: dataset, start_time, data (JSON: usa "
                 "json_extract(data, '$.colonna')). Elenco dei dataset: tool list_raw_datasets.",
}


@tool("read", simple=False)
def describe_schema(session: Session, args: NoArgs):
    """Tabelle e colonne del database SQLite, con il significato e le unità. Usalo prima di scrivere query SQL."""
    tables = []
    for t in SQLModel.metadata.sorted_tables:
        if t.name not in TABLE_NOTES:
            continue
        tables.append({"table": t.name, "notes": TABLE_NOTES[t.name],
                       "columns": [f"{c.name} {c.type}" + (f" -> {list(c.foreign_keys)[0].target_fullname}"
                                                          if c.foreign_keys else "") for c in t.columns]})
    offset_h = datetime.now(config.LOCAL_TZ).utcoffset().total_seconds() / 3600
    return {
        "conventions": (
            "I datetime (start_time, end_time, eaten_at, ts) sono in UTC senza fuso, formato "
            f"'YYYY-MM-DD HH:MM:SS.ffffff'. Il fuso dell'utente è {config.LOCAL_TZ} (oggi UTC{offset_h:+.0f}). "
            "Non usare 'localtime' (dipende dal server): per il giorno locale aggiungi l'offset, es. "
            f"date(start_time, '{offset_h:+.0f} hours'); con l'ora legale l'offset è un'ora in più."),
        "tables": tables,
    }


class SqlIn(BaseModel):
    sql: str = Field(description="Una sola istruzione SELECT (o WITH ... SELECT) per SQLite. "
                                 "Massimo 200 righe nel risultato: aggrega o usa LIMIT.")


@tool("read", simple=False)
def query_sql(session: Session, args: SqlIn):
    """Esegue una query SQL in SOLA LETTURA sul database. Usala solo quando i tool specifici non bastano.
    Chiama prima describe_schema se non conosci le colonne."""
    try:
        return sql_guard.run_select(args.sql)
    except sql_guard.SqlRejected as e:
        raise ToolError(str(e)) from e


# ---------- attività ----------

class ActivitiesIn(BaseModel):
    start: date | None = Field(None, description="Primo giorno (locale) incluso, YYYY-MM-DD")
    end: date | None = Field(None, description="Ultimo giorno (locale) incluso, YYYY-MM-DD")
    type: str | None = Field(None, description="Filtra per exercise_type, es. running, walking")
    limit: int = Field(50, ge=1, le=500)
    include_short: bool = Field(False, description="Includi anche le sessioni annullate dopo pochi secondi")


@tool("read")
def list_activities(session: Session, args: ActivitiesIn):
    """Elenco delle attività (corse, camminate, allenamenti) in un intervallo di date, le più recenti prima.
    Distanze in metri, durate in secondi, passo in secondi al km."""
    acts = activities.list_activities(session, args.start, args.end, args.type, args.limit, args.include_short)
    return {"count": len(acts), "activities": acts}


class IdIn(BaseModel):
    id: int = Field(description="Id dell'attività")


@tool("read")
def get_activity(session: Session, args: IdIn):
    """Dettaglio di un'attività: riassunto, splits al km e best effort."""
    return activities.run_detail(session, args.id, streams=False)


class SummaryIn(BaseModel):
    period: Literal["week", "month", "year"] = "week"
    count: int = Field(12, ge=1, le=60, description="Quanti periodi, a ritroso da quello corrente")


@tool("read")
def running_summary(session: Session, args: SummaryIn):
    """Totali di corsa (solo running e treadmill) per settimana, mese o anno: distanza, durata, numero di corse,
    passo medio. Include i totali del periodo corrente e di sempre."""
    return activities.stats_summary(session, args.period, args.count)


@tool("read")
def personal_records(session: Session, args: NoArgs):
    """Record personali di corsa (miglior tempo su 1 km, 5 km, 10 km, mezza...) e la corsa più lunga."""
    return activities.stats_records(session)


# ---------- pasti ----------

class MealsIn(BaseModel):
    start: date | None = Field(None, description="Primo giorno (locale) incluso, YYYY-MM-DD")
    end: date | None = Field(None, description="Ultimo giorno (locale) incluso, YYYY-MM-DD")
    limit: int = Field(50, ge=1, le=300)


@tool("read")
def list_meals(session: Session, args: MealsIn):
    """Pasti registrati, con le voci (id, alimento, grammi, macro) e i totali. I più recenti prima.
    Gli id delle voci servono per modificarle o eliminarle."""
    out = meals.list_meals(session, args.start, args.end, args.limit)
    return {"count": len(out), "meals": out}


class DaysIn(BaseModel):
    days: int = Field(7, ge=1, le=90, description="Quanti giorni, fino a oggi incluso")


@tool("read")
def daily_nutrition(session: Session, args: DaysIn):
    """Totali giornalieri di kcal, proteine, carboidrati, grassi e fibre, più gli integratori presi."""
    return {"days": meals.meals_daily(session, args.days)}


@tool("read")
def list_catalog(session: Session, args: NoArgs):
    """Catalogo personale: integratori e alimenti abituali con i valori per 100 g."""
    return {"items": meals.list_catalog(session)}


class FoodIn(BaseModel):
    name: str = Field(min_length=2, description="Nome dell'alimento, senza quantità (es. 'yogurt greco')")


@tool("read")
def search_food(session: Session, args: FoodIn):
    """Cerca i valori nutrizionali per 100 g di un alimento: prima nel catalogo personale, poi nel database
    alimenti (OpenFoodFacts + USDA). Per registrare o salvare pasti con i risultati scelti passa ai tool dei pasti
    `items` con l'id (ref_id) e il nome di ogni risultato e le quantità."""
    from ...food.catalog import search_catalog
    from ...food.lookup import remember
    results = search_catalog(session, args.name)
    if food.enabled():
        from ...food.search import search_foods
        rows, errors = search_foods(args.name, top_k=5)
        remember(rows)
        results += rows
        if errors and not rows:
            raise ToolError(f"Database alimenti non raggiungibile: {errors[0]}")
    elif not results:
        raise ToolError("Database alimenti non configurato: c'è solo il catalogo personale")
    return {"results": results}


class AnalyzeIn(BaseModel):
    text: str = Field(min_length=3, max_length=1000,
                      description="UN pasto in linguaggio naturale con le quantità, es. '80 g di pasta e una mela'")


@tool("read")
def analyze_meal_text(session: Session, args: AnalyzeIn):
    """Analizza la descrizione di un pasto con il motore dei pasti (Gemini cerca ogni alimento nel catalogo e nel
    database, sceglie il risultato e stima i grammi). Non scrive niente: restituisce `items` da passare così come
    sono a log_meal, add_to_meal, log_day_meals o save_meal_template. Per più pasti, una chiamata per pasto.
    Le voci con ai_estimate=true non sono state trovate nel database: i loro valori sono stime del modello.
    Se il motore non è disponibile, cerca gli alimenti con search_food e componi tu gli items."""
    if not food.enabled():
        raise ToolError("Motore dei pasti non configurato: cerca gli alimenti con search_food")
    from ...food import lookup
    from ...food.llm import ModelUnavailable, analyze_meal
    try:
        found = analyze_meal(args.text, lambda *a, **k: None)
    except ModelUnavailable as e:
        raise ToolError(f"{e} Nel frattempo puoi cercare gli alimenti con search_food e comporre tu gli items.") from e
    except Exception as e:
        raise ToolError(f"Analisi del pasto non riuscita: {e}") from e
    if not found:
        raise ToolError("Nessun alimento riconosciuto nel testo")
    lookup.remember_foods(found)
    items = lookup.as_refs(found)
    return {"items": items, "kcal": sum(i["kcal"] for i in items)}
