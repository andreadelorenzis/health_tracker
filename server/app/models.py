from datetime import datetime, timezone

from pydantic import NaiveDatetime
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# types that count as a run: only these end up in the Runs page, in records and in best efforts
RUN_TYPES = ("running", "treadmill")


class Run(SQLModel, table=True):
    """An activity (run, walk, other workout...). Datetimes are stored in UTC (naive).

    The table is still called "run" for compatibility with existing DBs.
    """
    id: int | None = Field(default=None, primary_key=True)
    start_time: NaiveDatetime = Field(index=True)
    end_time: NaiveDatetime
    exercise_type: str = "running"          # running | treadmill | walking | hiking | cycling | swimming | strength | yoga | elliptical | other
    auto_detected: bool = False             # detected automatically by the watch (e.g. a walk)
    title: str | None = None
    distance_m: float | None = None
    duration_s: float | None = None
    calories: float | None = None
    elevation_gain_m: float | None = None
    steps: int | None = None
    avg_hr: float | None = None
    max_hr: float | None = None
    avg_cadence: float | None = None        # steps/min
    has_route: bool = False
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class RunSource(SQLModel, table=True):
    """Links an external id (Health Connect / Samsung) to the run: enables upsert and dedup."""
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    source: str                              # health_connect | samsung_export
    external_id: str = Field(unique=True, index=True)
    received_at: NaiveDatetime = Field(default_factory=utcnow)


class HrSample(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    ts: NaiveDatetime
    bpm: int


class SpeedSample(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    ts: NaiveDatetime
    mps: float


class CadenceSample(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    ts: NaiveDatetime
    spm: float                               # steps per minute


class RunExtra(SQLModel, table=True):
    """Extra metrics of an activity, as JSON: {"metrics": {key: value}, "dynamics": {...}}.

    - metrics: single values (VO2max, sweat loss, max cadence, HR thresholds...), keys in ingest.EXTRA_KEYS;
    - dynamics: the watch's running technique (stiffness, contact time...), per metric
      {"overall_score", "score_ratio", "samples": [[seconds from start, value, score], ...]}.
    """
    run_id: int = Field(foreign_key="run.id", primary_key=True, ondelete="CASCADE")
    data: str = "{}"


class RoutePoint(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    ts: NaiveDatetime
    lat: float
    lon: float
    alt: float | None = None


class Meal(SQLModel, table=True):
    """A meal confirmed from the dashboard. eaten_at in UTC (naive)."""
    id: int | None = Field(default=None, primary_key=True)
    eaten_at: NaiveDatetime = Field(index=True)
    meal_type: str | None = None             # colazione | spuntino mattina | pranzo | spuntino pomeriggio | cena | spuntino sera
    raw_text: str = ""                       # original sentence, written or dictated
    source: str = "dashboard"
    saved_meal_id: int | None = None         # logged from a saved meal (for the most used meals)
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class MealItem(SQLModel, table=True):
    """A food or supplement of a meal. The final_* values are recomputed by the server."""
    id: int | None = Field(default=None, primary_key=True)
    meal_id: int = Field(foreign_key="meal.id", index=True, ondelete="CASCADE")
    kind: str = "food"                       # food | supplement
    source: str = "db"                       # db (food DB) | catalog (personal catalog)
    ref_id: str | None = None                # barcode / FDC id / "catalog:<id>"
    name: str
    brand: str | None = None
    amount: float                            # amount as said by the user
    unit: str = "g"                          # g | mg | ml | capsule | UI ...
    amount_g: float = 0                      # grams used for the computations
    estimated_amount: bool = False           # grams estimated from "1 banana", "2 fette"...
    food_group: str = ""                     # food/groups.py GROUPS; "" = to classify
    base_calories_100g: float = 0
    base_protein_100g: float = 0
    base_carbs_100g: float = 0
    base_fat_100g: float = 0
    base_fiber_100g: float = 0
    calories: float = 0
    protein: float = 0
    carbs: float = 0
    fat: float = 0
    fiber: float = 0


class CatalogItem(SQLModel, table=True):
    """Personal catalog: supplements and usual foods, searched before the food DB."""
    id: int | None = Field(default=None, primary_key=True)
    name: str
    aliases: str = ""                        # comma-separated
    kind: str = "supplement"                 # food | supplement
    default_unit: str = "g"
    default_amount: float = 0                # fixed dose (supplements) or usual serving; 0 = not given
    food_group: str = ""
    calories_100g: float = 0
    protein_100g: float = 0
    carbs_100g: float = 0
    fat_100g: float = 0
    fiber_100g: float = 0
    notes: str = ""                          # e.g. "1 capsula ≈ 1 g", the AI reads it too


class SavedMeal(SQLModel, table=True):
    """Saved meal («I miei pasti»), to log again with one tap."""
    id: int | None = Field(default=None, primary_key=True)
    name: str
    meal_type: str | None = None             # type suggested when it is logged
    notes: str = ""
    use_count: int = 0
    last_used_at: NaiveDatetime | None = None
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class SavedMealItem(SQLModel, table=True):
    """Item of a saved meal: same fields as MealItem, without the final values (recomputed when logging)."""
    id: int | None = Field(default=None, primary_key=True)
    saved_meal_id: int = Field(foreign_key="savedmeal.id", index=True, ondelete="CASCADE")
    kind: str = "food"
    source: str = "db"
    ref_id: str | None = None
    name: str
    brand: str | None = None
    amount: float
    unit: str = "g"
    amount_g: float = 0
    estimated_amount: bool = False
    food_group: str = ""
    base_calories_100g: float = 0
    base_protein_100g: float = 0
    base_carbs_100g: float = 0
    base_fat_100g: float = 0
    base_fiber_100g: float = 0


class FoodAnalysis(SQLModel, table=True):
    """Analysis of a meal text, run in the background: survives page reload and tab switch.

    running → done | error; closed when the draft is saved or discarded (or replaced by a new analysis).
    """
    id: int | None = Field(default=None, primary_key=True)
    status: str = Field(default="running", index=True)
    query: str = ""
    steps: str = "[]"                        # JSON [{icon, text, level, t}]
    result: str = ""                         # JSON {"meals": [...]} from day.plan_meals
    draft: str = ""                          # JSON of the draft edited in the preview (client format)
    error: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class AgentConversation(SQLModel, table=True):
    """A chat with the assistant. Messages are in the neutral format (agent/types.py)."""
    id: int | None = Field(default=None, primary_key=True)
    model_id: str
    title: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class AgentMessage(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(foreign_key="agentconversation.id", index=True, ondelete="CASCADE")
    seq: int
    data: str                                # JSON of the neutral Msg


class AgentAction(SQLModel, table=True):
    """Audit of every write proposed by the assistant: arguments, outcome and how to undo it.

    No FK to the conversation: the log stays even if the chat is deleted.
    """
    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(index=True)     # 0 for proposals coming from the MCP (no chat)
    source: str = "agent"                        # agent (dashboard chat) | mcp (proposal to approve)
    tool_call_id: str
    tool: str
    args: str                                # JSON of the validated arguments (those shown to the user)
    preview: str = ""                        # JSON of the preview shown in the confirmation card
    status: str = "pending"                  # pending | approved | rejected | failed | undone
    result: str = ""                         # JSON of the result returned to the model
    undo: str = ""                           # JSON {"kind": ..., ...} to undo
    model_id: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    decided_at: NaiveDatetime | None = None


class Setting(SQLModel, table=True):
    """App settings saved on the server (e.g. the Dashboard layout), as JSON."""
    key: str = Field(primary_key=True)
    value: str = ""
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class CoachReport(SQLModel, table=True):
    """Weekly report written by the assistant. week_start = Monday of the week (local ISO date)."""
    id: int | None = Field(default=None, primary_key=True)
    week_start: str = Field(unique=True, index=True)
    model_id: str = ""
    content: str = ""                        # markdown
    usage: str = ""                          # JSON {"input": n, "output": n}
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class NutritionReport(SQLModel, table=True):
    """Weekly nutrition report (nutrition_report.py), same shape as CoachReport."""
    id: int | None = Field(default=None, primary_key=True)
    week_start: str = Field(unique=True, index=True)
    model_id: str = ""
    content: str = ""
    usage: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class BestEffort(SQLModel, table=True):
    """Best time over a distance within a run (precomputed at ingest)."""
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    distance_m: int = Field(index=True)
    time_s: float
    estimated: bool = False                  # True = estimated from the average pace (no streams)
