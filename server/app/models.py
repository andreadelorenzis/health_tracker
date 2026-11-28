from datetime import datetime, timezone

from pydantic import NaiveDatetime
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# tipi che contano come corsa: solo questi finiscono nella pagina Corse, nei record e nei best effort
RUN_TYPES = ("running", "treadmill")


class Run(SQLModel, table=True):
    """Un'attività (corsa, camminata, altro allenamento...). I datetime sono salvati in UTC (naive).

    La tabella si chiama ancora "run" per compatibilità con i DB esistenti.
    """
    id: int | None = Field(default=None, primary_key=True)
    start_time: NaiveDatetime = Field(index=True)
    end_time: NaiveDatetime
    exercise_type: str = "running"          # running | treadmill | walking | hiking | cycling | swimming | strength | yoga | elliptical | other
    auto_detected: bool = False             # rilevata in automatico dall'orologio (es. camminata)
    title: str | None = None
    distance_m: float | None = None
    duration_s: float | None = None
    calories: float | None = None
    elevation_gain_m: float | None = None
    steps: int | None = None
    avg_hr: float | None = None
    max_hr: float | None = None
    avg_cadence: float | None = None        # passi/min
    has_route: bool = False
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class RunSource(SQLModel, table=True):
    """Collega un id esterno (Health Connect / Samsung) alla corsa: permette l'upsert e la dedup."""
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
    spm: float                               # passi al minuto


class RunExtra(SQLModel, table=True):
    """Metriche in più di un'attività, come JSON: {"metrics": {chiave: valore}, "dynamics": {...}}.

    - metrics: valori singoli (VO2max, sudore perso, cadenza massima, soglie di FC...), chiavi in ingest.EXTRA_KEYS;
    - dynamics: tecnica di corsa dell'orologio (rigidità, tempo di contatto...), per metrica
      {"overall_score", "score_ratio", "samples": [[secondi dall'inizio, valore, punteggio], ...]}.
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
    """Un pasto confermato dalla dashboard. eaten_at in UTC (naive)."""
    id: int | None = Field(default=None, primary_key=True)
    eaten_at: NaiveDatetime = Field(index=True)
    meal_type: str | None = None             # colazione | spuntino mattina | pranzo | spuntino pomeriggio | cena | spuntino sera
    raw_text: str = ""                       # frase originale scritta o dettata
    source: str = "dashboard"
    saved_meal_id: int | None = None         # registrato da un pasto salvato (per i pasti più usati)
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class MealItem(SQLModel, table=True):
    """Un alimento o integratore di un pasto. I valori final_* sono ricalcolati dal server."""
    id: int | None = Field(default=None, primary_key=True)
    meal_id: int = Field(foreign_key="meal.id", index=True, ondelete="CASCADE")
    kind: str = "food"                       # food | supplement
    source: str = "db"                       # db (TiDB) | catalog (catalogo personale)
    ref_id: str | None = None                # barcode / id FDC / "catalog:<id>"
    name: str
    brand: str | None = None
    amount: float                            # quantità come detta dall'utente
    unit: str = "g"                          # g | mg | ml | capsule | UI ...
    amount_g: float = 0                      # grammi usati per i calcoli
    estimated_amount: bool = False           # grammi stimati da "1 banana", "2 fette"...
    food_group: str = ""                     # food/groups.py GROUPS; "" = da classificare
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
    """Catalogo personale: integratori e alimenti abituali, cercati prima di TiDB."""
    id: int | None = Field(default=None, primary_key=True)
    name: str
    aliases: str = ""                        # separati da virgola
    kind: str = "supplement"                 # food | supplement
    default_unit: str = "g"
    default_amount: float = 0                # dose fissa (integratori) o porzione abituale; 0 = non indicata
    food_group: str = ""
    calories_100g: float = 0
    protein_100g: float = 0
    carbs_100g: float = 0
    fat_100g: float = 0
    fiber_100g: float = 0
    notes: str = ""                          # es. "1 capsula ≈ 1 g", lo legge anche l'AI


class SavedMeal(SQLModel, table=True):
    """Pasto salvato («I miei pasti»), da registrare di nuovo con un tocco."""
    id: int | None = Field(default=None, primary_key=True)
    name: str
    meal_type: str | None = None             # tipo proposto quando lo si registra
    notes: str = ""
    use_count: int = 0
    last_used_at: NaiveDatetime | None = None
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class SavedMealItem(SQLModel, table=True):
    """Voce di un pasto salvato: stessi campi di MealItem, senza i valori finali (si ricalcolano registrando)."""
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
    """Analisi di un testo di pasti, eseguita in background: sopravvive a ricarica della pagina e cambio scheda.

    running → done | error; closed quando la bozza viene salvata o scartata (o sostituita da una nuova analisi).
    """
    id: int | None = Field(default=None, primary_key=True)
    status: str = Field(default="running", index=True)
    query: str = ""
    steps: str = "[]"                        # JSON [{icon, text, level, t}]
    result: str = ""                         # JSON {"meals": [...]} di day.plan_meals
    draft: str = ""                          # JSON della bozza modificata nell'anteprima (formato del client)
    error: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class AgentConversation(SQLModel, table=True):
    """Una chat con l'assistente. I messaggi sono nel formato neutro (agent/types.py)."""
    id: int | None = Field(default=None, primary_key=True)
    model_id: str
    title: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class AgentMessage(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(foreign_key="agentconversation.id", index=True, ondelete="CASCADE")
    seq: int
    data: str                                # JSON del Msg neutro


class AgentAction(SQLModel, table=True):
    """Audit di ogni scrittura proposta dall'assistente: argomenti, esito e come annullarla.

    Niente FK verso la conversazione: il log resta anche se la chat viene cancellata.
    """
    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(index=True)     # 0 per le proposte arrivate dall'MCP (nessuna chat)
    source: str = "agent"                        # agent (chat della dashboard) | mcp (proposta da approvare)
    tool_call_id: str
    tool: str
    args: str                                # JSON degli argomenti validati (quelli mostrati all'utente)
    preview: str = ""                        # JSON dell'anteprima mostrata nella card di conferma
    status: str = "pending"                  # pending | approved | rejected | failed | undone
    result: str = ""                         # JSON del risultato restituito al modello
    undo: str = ""                           # JSON {"kind": ..., ...} per annullare
    model_id: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    decided_at: NaiveDatetime | None = None


class Setting(SQLModel, table=True):
    """Impostazioni dell'app salvate sul server (es. il layout della Dashboard), come JSON."""
    key: str = Field(primary_key=True)
    value: str = ""
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class CoachReport(SQLModel, table=True):
    """Report settimanale scritto dall'assistente. week_start = lunedì della settimana (data locale ISO)."""
    id: int | None = Field(default=None, primary_key=True)
    week_start: str = Field(unique=True, index=True)
    model_id: str = ""
    content: str = ""                        # markdown
    usage: str = ""                          # JSON {"input": n, "output": n}
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class NutritionReport(SQLModel, table=True):
    """Report settimanale dell'alimentazione (nutrition_report.py), stessa forma di CoachReport."""
    id: int | None = Field(default=None, primary_key=True)
    week_start: str = Field(unique=True, index=True)
    model_id: str = ""
    content: str = ""
    usage: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class BestEffort(SQLModel, table=True):
    """Miglior tempo su una distanza dentro una corsa (precalcolato all'ingest)."""
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    distance_m: int = Field(index=True)
    time_s: float
    estimated: bool = False                  # True = stimato dal passo medio (niente stream)
