"""Read tools: no side effects, run without confirmation."""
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
    """Current local date and time, with weekday and timezone."""
    n = datetime.now(config.LOCAL_TZ)
    return {"now": n.isoformat(timespec="minutes"), "weekday": n.strftime("%A"), "timezone": str(config.LOCAL_TZ)}


# ---------- generic SQL ----------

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
    """Tables and columns of the SQLite database, with meaning and units. Use it before writing SQL queries."""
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
    """Runs a READ-ONLY SQL query on the database. Use it only when the specific tools are not enough.
    Call describe_schema first if you do not know the columns."""
    try:
        return sql_guard.run_select(args.sql)
    except sql_guard.SqlRejected as e:
        raise ToolError(str(e)) from e


# ---------- activities ----------

class ActivitiesIn(BaseModel):
    start: date | None = Field(None, description="Primo giorno (locale) incluso, YYYY-MM-DD")
    end: date | None = Field(None, description="Ultimo giorno (locale) incluso, YYYY-MM-DD")
    type: str | None = Field(None, description="Filtra per exercise_type, es. running, walking")
    limit: int = Field(50, ge=1, le=500)
    include_short: bool = Field(False, description="Includi anche le sessioni annullate dopo pochi secondi")


@tool("read")
def list_activities(session: Session, args: ActivitiesIn):
    """List of activities (runs, walks, workouts) in a date range, most recent first.
    Distances in meters, durations in seconds, pace in seconds per km."""
    acts = activities.list_activities(session, args.start, args.end, args.type, args.limit, args.include_short)
    return {"count": len(acts), "activities": acts}


class IdIn(BaseModel):
    id: int = Field(description="Id dell'attività")


@tool("read")
def get_activity(session: Session, args: IdIn):
    """Detail of an activity: summary, km splits and best efforts."""
    return activities.run_detail(session, args.id, streams=False)


class SummaryIn(BaseModel):
    period: Literal["week", "month", "year"] = "week"
    count: int = Field(12, ge=1, le=60, description="Quanti periodi, a ritroso da quello corrente")


@tool("read")
def running_summary(session: Session, args: SummaryIn):
    """Running totals (running and treadmill only) per week, month or year: distance, duration, number of runs,
    average pace. Includes the totals of the current period and all-time."""
    return activities.stats_summary(session, args.period, args.count)


@tool("read")
def personal_records(session: Session, args: NoArgs):
    """Personal running records (best time over 1 km, 5 km, 10 km, half...) and the longest run."""
    return activities.stats_records(session)


# ---------- meals ----------

class MealsIn(BaseModel):
    start: date | None = Field(None, description="Primo giorno (locale) incluso, YYYY-MM-DD")
    end: date | None = Field(None, description="Ultimo giorno (locale) incluso, YYYY-MM-DD")
    limit: int = Field(50, ge=1, le=300)


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def list_meals(session: Session, args: MealsIn):
    """Logged meals, with their items (id, food, grams, macros) and totals. Most recent first.
    Item ids are needed to edit or delete them."""
    out = meals.list_meals(session, args.start, args.end, args.limit)
    return {"count": len(out), "meals": out}


class DaysIn(BaseModel):
    days: int = Field(7, ge=1, le=90, description="Quanti giorni, fino a oggi incluso")


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def daily_nutrition(session: Session, args: DaysIn):
    """Daily totals of kcal, protein, carbs, fat and fiber, plus the supplements taken."""
    return {"days": meals.meals_daily(session, args.days)}


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def list_catalog(session: Session, args: NoArgs):
    """Personal catalog: supplements and usual foods with values per 100 g."""
    return {"items": meals.list_catalog(session)}


class FoodIn(BaseModel):
    name: str = Field(min_length=2, description="Nome dell'alimento, senza quantità (es. 'yogurt greco')")


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def search_food(session: Session, args: FoodIn):
    """Looks up the nutrition values per 100 g of a food: first in the personal catalog, then in the food
    database (OpenFoodFacts + USDA). To log or save meals with the chosen results pass the meal tools
    `items` with the id (ref_id) and name of each result and the amounts."""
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


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def analyze_meal_text(session: Session, args: AnalyzeIn):
    """Analyzes a meal description with the meal engine (Gemini looks up each food in the catalog and in the
    database, picks the result and estimates the grams). Writes nothing: returns `items` to pass as they
    are to log_meal, add_to_meal, log_day_meals or save_meal_template. For several meals, one call per meal.
    Items with ai_estimate=true were not found in the database: their values are model estimates.
    If the engine is not available, look the foods up with search_food and build the items yourself."""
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
