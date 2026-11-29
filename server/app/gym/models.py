"""Tabelle della palestra. Datetime in UTC naive."""
from pydantic import NaiveDatetime
from sqlmodel import Field, SQLModel

from ..models import utcnow


class Exercise(SQLModel, table=True):
    """Esercizio della libreria (free-exercise-db, pubblico dominio) o personalizzato."""
    id: str = Field(primary_key=True)        # slug, es. "Barbell_Squat"; i personalizzati iniziano con "custom-"
    name_it: str = ""
    name_en: str = ""
    aliases: str = ""
    category: str = "strength"               # strength | stretching | cardio | plyometrics | powerlifting | ...
    primary_muscles: str = ""                # separati da virgola
    secondary_muscles: str = ""
    equipment: str = ""
    level: str = ""
    mechanic: str = ""
    force: str = ""
    instructions: str = "[]"                 # JSON: lista di passi (inglese)
    images: str = "[]"                       # JSON: percorsi nel repository del dataset
    video_url: str = ""
    notes: str = ""
    is_custom: bool = False


class WorkoutTemplate(SQLModel, table=True):
    """Blueprint di un allenamento: un documento JSON validato da gym/schema.py."""
    id: int | None = Field(default=None, primary_key=True)
    name: str
    notes: str = ""
    data: str = "{}"
    archived: bool = False
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class WorkoutSession(SQLModel, table=True):
    """Un allenamento svolto (o in corso). L'id è un UUID generato dal client: serve alla sincronizzazione."""
    id: str = Field(primary_key=True)
    template_id: int | None = None
    template_snapshot: str = ""              # il blueprint com'era all'avvio
    name: str = "Allenamento"
    started_at: NaiveDatetime = Field(index=True)
    ended_at: NaiveDatetime | None = None
    status: str = "in_progress"              # in_progress | completed | discarded
    notes: str = ""
    rpe: float | None = None                 # fatica percepita 1-10
    source: str = "web"                      # web | android | wear | assistant
    run_id: int | None = Field(default=None, index=True)
    cur_ex: int | None = None                # esercizio corrente (SessionDoc.cur_ex): per riprendere su un altro dispositivo
    rev: int = 0                             # cresce a ogni salvataggio: dashboard e orologio vedono se è cambiata
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class SessionExercise(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="workoutsession.id", index=True, ondelete="CASCADE")
    position: int = 0
    block_index: int = 0
    block_kind: str = "straight"             # straight | superset | circuit | emom | amrap | interval
    block_name: str = ""                     # nome del blocco (es. Riscaldamento), uguale per gli esercizi del blocco
    exercise_id: str
    rest_s: int | None = None
    notes: str = ""


class SessionSet(SQLModel, table=True):
    id: str = Field(primary_key=True)        # UUID
    session_exercise_id: int = Field(foreign_key="sessionexercise.id", index=True, ondelete="CASCADE")
    position: int = 0
    round: int = 1
    set_type: str = "normal"                 # warmup | normal | drop | failure | amrap
    status: str = "planned"                  # planned | done | skipped
    target_reps: int | None = None
    target_reps_max: int | None = None
    target_weight_kg: float | None = None
    target_duration_s: int | None = None
    target_distance_m: float | None = None
    target_rpe: float | None = None
    rest_s: int | None = None
    rest_taken_s: int | None = None          # recupero effettivo prima di questa serie (dal completamento precedente)
    reps: int | None = None
    weight_kg: float | None = None
    duration_s: int | None = None
    distance_m: float | None = None
    rpe: float | None = None
    hr_avg: float | None = None
    hr_max: float | None = None
    started_at: NaiveDatetime | None = None
    completed_at: NaiveDatetime | None = None
    notes: str = ""


class BodyMeasurement(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    ts: NaiveDatetime = Field(index=True)
    kind: str                                # weight | body_fat | neck | chest | waist | hips | arm_l | ...
    value: float
    unit: str = "cm"
    notes: str = ""


class ProgressMedia(SQLModel, table=True):
    """Foto o video di progresso. Il file sta in data/media/progress/ e si serve solo con autenticazione."""
    id: int | None = Field(default=None, primary_key=True)
    ts: NaiveDatetime = Field(index=True)
    kind: str = "photo"                      # photo | video
    path: str                                # relativo a data/media/progress/
    mime: str = ""
    size: int = 0
    tag: str = ""                            # fronte | lato | retro
    notes: str = ""
    session_id: str | None = None
