"""Schema dei blueprint (WorkoutTemplate.data) e del documento di una sessione (per la sincronizzazione)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

BlockKind = Literal["straight", "superset", "circuit", "emom", "amrap", "interval"]
SetType = Literal["warmup", "normal", "drop", "failure", "amrap"]
SetStatus = Literal["planned", "done", "skipped"]


class TemplateSet(BaseModel):
    type: SetType = "normal"
    reps: int | None = Field(None, ge=0, le=1000)
    reps_max: int | None = Field(None, ge=0, le=1000, description="Per un intervallo, es. 8-12")
    weight_kg: float | None = Field(None, ge=0, le=1000)
    duration_s: int | None = Field(None, ge=0, le=24 * 3600)
    distance_m: float | None = Field(None, ge=0, le=100_000)
    rpe: float | None = Field(None, ge=1, le=10)
    rest_s: int | None = Field(None, ge=0, le=3600)


class TemplateExercise(BaseModel):
    exercise_id: str = Field(min_length=1, max_length=120)
    notes: str = Field("", max_length=500)
    rest_s: int | None = Field(None, ge=0, le=3600, description="Recupero tra le serie, se non indicato nella serie")
    sets: list[TemplateSet] = Field(default_factory=lambda: [TemplateSet()], min_length=1, max_length=30)


class TemplateBlock(BaseModel):
    kind: BlockKind = "straight"
    rounds: int = Field(1, ge=1, le=50, description="Giri, per superset, circuiti, EMOM, intervalli")
    rest_between_rounds_s: int | None = Field(None, ge=0, le=3600)
    time_cap_s: int | None = Field(None, ge=0, le=4 * 3600, description="Durata massima (AMRAP) o totale (EMOM)")
    work_s: int | None = Field(None, ge=0, le=3600, description="Intervalli: secondi di lavoro")
    rest_s: int | None = Field(None, ge=0, le=3600, description="Intervalli: secondi di recupero")
    name: str = Field("", max_length=80, description="es. Riscaldamento, Stretching")
    notes: str = Field("", max_length=500)
    exercises: list[TemplateExercise] = Field(min_length=1, max_length=30)


class TemplateData(BaseModel):
    schema_version: Literal[1] = 1
    blocks: list[TemplateBlock] = Field(default_factory=list, max_length=30)


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    notes: str = Field("", max_length=2000)
    blocks: list[TemplateBlock] = Field(default_factory=list, max_length=30)


# ---------- documento di una sessione (PUT /api/gym/sessions/{id}) ----------

class SetDoc(BaseModel):
    id: str = Field(min_length=8, max_length=64)
    round: int = Field(1, ge=1, le=50)
    set_type: SetType = "normal"
    status: SetStatus = "planned"
    target_reps: int | None = Field(None, ge=0, le=1000)
    target_reps_max: int | None = Field(None, ge=0, le=1000)
    target_weight_kg: float | None = Field(None, ge=0, le=1000)
    target_duration_s: int | None = Field(None, ge=0, le=24 * 3600)
    target_distance_m: float | None = Field(None, ge=0, le=100_000)
    target_rpe: float | None = Field(None, ge=1, le=10)
    rest_s: int | None = Field(None, ge=0, le=3600)
    rest_taken_s: int | None = Field(None, ge=0, le=24 * 3600, description="Recupero effettivo prima della serie, in secondi")
    reps: int | None = Field(None, ge=0, le=1000)
    weight_kg: float | None = Field(None, ge=0, le=1000)
    duration_s: int | None = Field(None, ge=0, le=24 * 3600)
    distance_m: float | None = Field(None, ge=0, le=100_000)
    rpe: float | None = Field(None, ge=1, le=10)
    hr_avg: float | None = Field(None, gt=20, lt=260)
    hr_max: float | None = Field(None, gt=20, lt=260)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    notes: str = Field("", max_length=500)


class ExerciseDoc(BaseModel):
    exercise_id: str = Field(min_length=1, max_length=120)
    block_index: int = Field(0, ge=0, le=100)
    block_kind: BlockKind = "straight"
    block_name: str = Field("", max_length=80)
    rest_s: int | None = Field(None, ge=0, le=3600)
    notes: str = Field("", max_length=500)
    sets: list[SetDoc] = Field(default_factory=list, max_length=60)


class SessionDoc(BaseModel):
    template_id: int | None = None
    name: str = Field("Allenamento", min_length=1, max_length=120)
    started_at: datetime
    ended_at: datetime | None = None
    status: Literal["in_progress", "completed", "discarded"] = "in_progress"
    notes: str = Field("", max_length=2000)
    rpe: float | None = Field(None, ge=1, le=10)
    source: str = Field("web", max_length=20)
    exercises: list[ExerciseDoc] = Field(default_factory=list, max_length=60)
    # esercizio corrente (indice in exercises; -1 = finiti): chi riprende l'allenamento su un altro dispositivo
    # (dashboard ↔ orologio) riparte da qui. Senza, è il primo con serie da fare.
    cur_ex: int | None = Field(None, ge=-1)
    # revisione del server su cui il client ha fatto le sue modifiche (SessionDoc.rev ← risposta del PUT). Se nel
    # frattempo l'altro dispositivo ha salvato, le serie che lì risultano fatte non tornano «da fare».
    rev: int | None = Field(None, ge=0)
    # dati dell'orologio (app Palestra): battito [[epoch ms, bpm], ...], calorie, durata senza le pause.
    # Non si salvano nella sessione: alla chiusura passano all'attività collegata.
    hr: list[tuple[int, int]] = Field(default_factory=list, max_length=20_000)
    calories: float | None = Field(None, ge=0, le=20_000)
    active_s: int | None = Field(None, ge=0, le=24 * 3600)

    @field_validator("hr")
    @classmethod
    def _valid_hr(cls, v):
        return [(t, b) for t, b in v if 20 < b < 260 and t > 0]

    @model_validator(mode="after")
    def _times(self):
        if self.ended_at and self.ended_at < self.started_at:
            raise ValueError("la fine è prima dell'inizio")
        ids = [s.id for e in self.exercises for s in e.sets]
        if len(ids) != len(set(ids)):
            raise ValueError("id delle serie duplicati")
        if self.cur_ex is not None and self.cur_ex >= len(self.exercises):
            self.cur_ex = None
        return self
