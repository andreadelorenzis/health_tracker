"""Optional modules: activities, runs, gym, sleep, meals.

A disabled module disappears from the menu and the dashboard (on all devices) and its tools are no longer given
to the assistant, the coach and the MCP. The data stays, imports continue and the APIs still answer: turning
the module back on restores everything as it was.

The choice is saved on the server (Settings → Modules, `PUT /api/modules` or the `set_modules` tool). Until it
has ever been saved, the modules of the `MODULES` variable in `.env` apply (default: all).
"""
import json

from pydantic import BaseModel, Field
from sqlmodel import Session

from . import config
from .db import get_engine
from .models import Setting, utcnow

MODULES = {"activities": "Attività", "runs": "Corse", "gym": "Palestra", "sleep": "Sonno", "food": "Pasti"}
KEY = "modules"

# module of each assistant tool; those not listed (time, schema, SQL, generic metrics) always stay
TOOL_MODULES = {
    "activities": ["list_activities", "get_activity", "add_activity", "update_activity", "delete_activity", "training_load"],
    "runs": ["running_summary", "personal_records"],
    "sleep": ["sleep_summary", "list_sleep", "add_sleep", "delete_sleep"],
    "gym": ["search_exercises", "list_workout_templates", "list_workout_sessions", "get_workout_session",
            "active_workout_session", "exercise_history", "gym_progress", "list_measurements", "create_workout_template",
            "update_workout_template", "manage_workout_template", "start_workout_session", "update_session_set",
            "edit_workout_session", "add_measurement", "delete_measurement", "create_custom_exercise"],
    "food": ["list_meals", "daily_nutrition", "list_catalog", "search_food", "analyze_meal_text", "log_meal",
             "log_day_meals", "add_to_meal", "update_meal", "update_meal_item", "delete_meal_item", "move_meal_item",
             "delete_meal", "add_catalog_item", "update_catalog_item", "delete_catalog_item", "list_saved_meals",
             "save_meal_template", "update_saved_meal", "delete_saved_meal", "log_saved_meal", "log_catalog_item",
             "nutrition_trends", "top_foods", "supplement_adherence", "nutrition_score", "nutrition_goals",
             "set_nutrition_goals"],
}
ALWAYS = {"now", "describe_schema", "query_sql", "list_metrics", "metric_series", "list_raw_datasets",
          "set_modules", "list_modules",
          # nutrition read from LibreMeal (agent/tools/libremeal_tools.py): on when LIBREMEAL_URL is set
          "libremeal_nutrition", "libremeal_meals", "libremeal_trends", "libremeal_score", "libremeal_top_foods",
          "libremeal_supplements"}
MODULE_OF = {name: m for m, names in TOOL_MODULES.items() for name in names}


def env_default() -> list[str]:
    raw = (config.MODULES or "").strip()
    if not raw or raw.lower() == "all":
        return list(MODULES)
    wanted = {x.strip().lower() for x in raw.split(",")}
    return [m for m in MODULES if m in wanted]


def enabled(session: Session | None = None) -> list[str]:
    def read(s: Session) -> list[str]:
        row = s.get(Setting, KEY)
        if row is None:
            return env_default()
        on = set(json.loads(row.value or "[]"))
        return [m for m in MODULES if m in on]
    if session is not None:
        return read(session)
    with Session(get_engine()) as s:
        return read(s)


def is_on(module: str, session: Session | None = None) -> bool:
    return module in enabled(session)


def tool_on(name: str, on: list[str]) -> bool:
    m = MODULE_OF.get(name)
    return m is None or m in on


class ModulesIn(BaseModel):
    enabled: list[str] = Field(description="I moduli da tenere accesi: activities, runs, gym, sleep, food")


def save(session: Session, wanted: list[str]) -> list[str]:
    bad = [m for m in wanted if m not in MODULES]
    if bad:
        from .errors import ServiceError
        raise ServiceError(f"Moduli sconosciuti: {', '.join(bad)}. Validi: {', '.join(MODULES)}")
    row = session.get(Setting, KEY) or Setting(key=KEY)
    row.value, row.updated_at = json.dumps([m for m in MODULES if m in set(wanted)]), utcnow()
    session.add(row)
    session.commit()
    return enabled(session)


def state(session: Session) -> dict:
    on = enabled(session)
    return {"enabled": on, "modules": [{"id": m, "label": label, "on": m in on} for m, label in MODULES.items()]}
