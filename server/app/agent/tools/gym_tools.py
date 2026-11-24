"""Tool dell'assistente per la palestra.

Regola: con un allenamento in corso, "modifica l'allenamento" vuol dire modificare la SESSIONE. I tool dei
blueprint vengono rifiutati dal server finché la sessione non è terminata (errore 409 restituito al modello).
Foto e video di progresso non hanno tool: l'assistente non li vede.
"""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from sqlmodel import Session

from ...gym import exercises as gex
from ...gym import service as gym
from ...gym.models import WorkoutTemplate
from ...gym.schema import SetType, TemplateBlock, TemplateIn
from .read import NoArgs
from .registry import Preview, ToolError, WriteResult, tool
from .write import UNDO


# ---------- lettura ----------

class ExSearchIn(BaseModel):
    q: str = Field("", description="Nome in italiano o inglese, es. 'panca', 'squat', 'lat machine'")
    muscle: str = Field("", description="Muscolo, es. petto, dorsali, quadricipiti, femorali, spalle, bicipiti")
    equipment: str = Field("", description="Attrezzo, es. bilanciere, manubri, cavi, macchina, corpo libero")
    limit: int = Field(15, ge=1, le=50)


@tool("read")
def search_exercises(session: Session, a: ExSearchIn):
    """Cerca nella libreria esercizi della palestra. Restituisce gli id da usare nei workout e nelle sessioni."""
    return {"exercises": gex.search_exercises(session, a.q, a.muscle, a.equipment, "", a.limit)}


class TemplatesIn(BaseModel):
    include_archived: bool = False


@tool("read")
def list_workout_templates(session: Session, a: TemplatesIn):
    """I workout salvati (blueprint): blocchi, esercizi, serie con ripetizioni, kg e recuperi."""
    return {"templates": gym.list_templates(session, a.include_archived)}


class SessionsIn(BaseModel):
    start: date | None = Field(None, description="Primo giorno incluso")
    end: date | None = Field(None, description="Ultimo giorno incluso")
    limit: int = Field(10, ge=1, le=100)


@tool("read")
def list_workout_sessions(session: Session, a: SessionsIn):
    """Allenamenti in palestra svolti: data, durata, serie fatte, volume (kg) ed esercizi."""
    return {"sessions": gym.list_sessions(session, a.start, a.end, a.limit)}


class SessionIdIn(BaseModel):
    session_id: str = Field(description="Id (UUID) della sessione")


@tool("read")
def get_workout_session(session: Session, a: SessionIdIn):
    """Dettaglio di un allenamento: ogni esercizio con le serie (id, obiettivo, fatto, stato, FC)."""
    return gym.session_dict(session, a.session_id)


@tool("read")
def active_workout_session(session: Session, a: NoArgs):
    """L'allenamento in corso, se c'è, con gli id delle serie e degli esercizi (posizione nella lista = exercise_index)."""
    act = gym.active_session(session)
    return {"session": gym.session_dict(session, act.id) if act else None}


class HistoryIn(BaseModel):
    exercise_id: str
    limit: int = Field(10, ge=1, le=50)


@tool("read")
def exercise_history(session: Session, a: HistoryIn):
    """Storico personale di un esercizio: serie di ogni sessione, volume e 1RM stimato, con il migliore."""
    return gym.exercise_history(session, a.exercise_id, a.limit)


class ProgressIn(BaseModel):
    days: int = Field(30, ge=7, le=365)


@tool("read")
def gym_progress(session: Session, a: ProgressIn):
    """Riepilogo palestra: sessioni, volume per settimana, serie per gruppo muscolare (7 e 30 giorni), record recenti."""
    return gym.progress(session, a.days)


class MeasIn(BaseModel):
    kind: str | None = Field(None, description="weight, body_fat, neck, chest, waist, hips, arm_r, arm_l, forearm, thigh_r, thigh_l, calf")


@tool("read")
def list_measurements(session: Session, a: MeasIn):
    """Misure corporee registrate a mano (peso, circonferenze...)."""
    return {"measurements": gym.list_measurements(session, a.kind, 100)}


# ---------- scrittura: blueprint ----------

def _tpl_lines(session: Session, blocks: list[TemplateBlock]) -> list[str]:
    names = gym._names(session, [e.exercise_id for b in blocks for e in b.exercises])
    lines = []
    for b in blocks:
        head = f"[{b.name or b.kind}{f' · {b.rounds} giri' if b.rounds > 1 else ''}] "
        for e in b.exercises:
            ex = names.get(e.exercise_id)
            sets = ", ".join(f"{s.reps or '?'}{'-' + str(s.reps_max) if s.reps_max else ''}"
                             f"{f'×{s.weight_kg:g}kg' if s.weight_kg else ''}{f' {s.duration_s}s' if s.duration_s else ''}"
                             for s in e.sets)
            lines.append(f"{head}{(ex.name_it or ex.name_en) if ex else e.exercise_id + ' (inesistente!)'}: {sets}")
            head = ""
    return lines


class CreateTemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    notes: str = ""
    blocks: list[TemplateBlock] = Field(min_length=1, max_length=30, description=(
        "Blocchi: kind straight (serie classiche) | circuit (esercizi alternati, una serie a testa: il giro N è la serie "
        "N di ognuno, quindi metti in ogni esercizio una serie per giro e rounds 1) | emom | amrap | interval (questi "
        "con rounds); exercises con exercise_id (da search_exercises) e sets (reps, weight_kg, duration_s, rest_s, type)."))


def _preview_create_tpl(session, a: CreateTemplateIn, emit) -> Preview:
    gym.assert_no_active(session)
    gym._check_exercises(session, a.blocks)
    return Preview(title=f"Crea il workout «{a.name}»", details=_tpl_lines(session, a.blocks))


@tool("write", preview=_preview_create_tpl)
def create_workout_template(session: Session, a: CreateTemplateIn, frozen: dict):
    """Crea un nuovo workout (blueprint). Non si può durante un allenamento in corso."""
    t = gym.create_template(session, TemplateIn(name=a.name, notes=a.notes, blocks=a.blocks))
    return WriteResult(t, {"kind": "delete_template", "id": t["id"]})


class UpdateTemplateIn(BaseModel):
    template_id: int
    name: str | None = Field(None, max_length=120)
    notes: str | None = None
    blocks: list[TemplateBlock] | None = Field(None, description="Se indicato, sostituisce TUTTI i blocchi del workout")

    @model_validator(mode="after")
    def _something(self):
        if self.name is None and self.notes is None and self.blocks is None:
            raise ValueError("indica almeno name, notes o blocks")
        return self


def _preview_update_tpl(session, a: UpdateTemplateIn, emit) -> Preview:
    gym.assert_no_active(session)
    t = gym.template_dict(session, gym.get_template(session, a.template_id))
    lines = []
    if a.name:
        lines.append(f"Nome: {t['name']} → {a.name}")
    if a.blocks is not None:
        gym._check_exercises(session, a.blocks)
        lines += ["Nuovo contenuto:"] + _tpl_lines(session, a.blocks)
    if a.notes is not None:
        lines.append(f"Note: {a.notes or '—'}")
    return Preview(title=f"Modifica il workout «{t['name']}»", details=lines)


@tool("write", preview=_preview_update_tpl)
def update_workout_template(session: Session, a: UpdateTemplateIn, frozen: dict):
    """Modifica un workout salvato (blueprint). Durante un allenamento in corso è vietato: modifica la sessione."""
    t = gym.get_template(session, a.template_id)
    snap = t.model_dump(mode="json")
    cur = gym.template_dict(session, t)
    data = TemplateIn(name=a.name or t.name, notes=t.notes if a.notes is None else a.notes,
                      blocks=a.blocks if a.blocks is not None else [TemplateBlock.model_validate(b) for b in cur["blocks"]])
    return WriteResult(gym.update_template(session, a.template_id, data), {"kind": "restore_template", "snapshot": snap})


class TemplateIdIn(BaseModel):
    template_id: int
    action: Literal["archive", "unarchive", "delete", "duplicate"] = "archive"


def _preview_tpl_action(session, a: TemplateIdIn, emit) -> Preview:
    gym.assert_no_active(session)
    t = gym.get_template(session, a.template_id)
    verb = {"archive": "Archivia", "unarchive": "Ripristina", "delete": "Elimina", "duplicate": "Duplica"}[a.action]
    return Preview(title=f"{verb} il workout «{t.name}»")


@tool("write", preview=_preview_tpl_action)
def manage_workout_template(session: Session, a: TemplateIdIn, frozen: dict):
    """Archivia, ripristina, elimina o duplica un workout salvato."""
    snap = gym.get_template(session, a.template_id).model_dump(mode="json")
    if a.action == "duplicate":
        t = gym.duplicate_template(session, a.template_id)
        return WriteResult(t, {"kind": "delete_template", "id": t["id"]})
    if a.action == "delete":
        out = gym.delete_template(session, a.template_id)
    else:
        out = gym.set_archived(session, a.template_id, a.action == "archive")
    return WriteResult(out, {"kind": "restore_template", "snapshot": snap})


# ---------- scrittura: sessione ----------

class StartIn(BaseModel):
    template_id: int | None = Field(None, description="Workout da cui partire; vuoto = allenamento libero")
    name: str | None = None


def _preview_start(session, a: StartIn, emit) -> Preview:
    if act := gym.active_session(session):
        raise ToolError(f"C'è già un allenamento in corso («{act.name}»)")
    if a.template_id:
        t = gym.template_dict(session, gym.get_template(session, a.template_id))
        return Preview(title=f"Inizia l'allenamento «{a.name or t['name']}»",
                       details=[f"{e['name']}: {len(e['sets'])} serie" for b in t["blocks"] for e in b["exercises"]])
    return Preview(title=f"Inizia un allenamento libero{f' «{a.name}»' if a.name else ''}")


@tool("write", preview=_preview_start)
def start_workout_session(session: Session, a: StartIn, frozen: dict):
    """Avvia un allenamento (da un workout salvato o libero). Le modifiche successive cambiano solo la sessione."""
    out = gym.start_session(session, a.template_id, a.name, source="assistant")
    return WriteResult(out, {"kind": "delete_session", "id": out["id"]})


def _snap_undo(session, session_id: str) -> dict:
    return {"kind": "restore_session", "snapshot": gym.session_snapshot(session, session_id)}


def _set_line(session, set_id: str) -> tuple[str, str]:
    session_id = gym.session_of_set(session, set_id)
    d = gym.session_dict(session, session_id)
    for e in d["exercises"]:
        for i, s in enumerate(e["sets"]):
            if s["id"] == set_id:
                return session_id, f"{e['name']}, serie {i + 1} ({s['status']})"
    raise ToolError("Serie non trovata")


class UpdateSetIn(BaseModel):
    set_id: str = Field(description="Id della serie (da active_workout_session o get_workout_session)")
    status: Literal["planned", "done", "skipped"] | None = None
    reps: int | None = Field(None, ge=0, le=1000)
    weight_kg: float | None = Field(None, ge=0, le=1000)
    duration_s: int | None = Field(None, ge=0, le=86400)
    target_reps: int | None = Field(None, ge=0, le=1000)
    target_weight_kg: float | None = Field(None, ge=0, le=1000)
    rpe: float | None = Field(None, ge=1, le=10)
    set_type: SetType | None = None
    notes: str | None = Field(None, max_length=500)


def _preview_update_set(session, a: UpdateSetIn, emit) -> Preview:
    _, line = _set_line(session, a.set_id)
    changes = [f"{k}: {v}" for k, v in a.model_dump(exclude={"set_id"}, exclude_none=True).items()]
    if not changes:
        raise ToolError("Nessuna modifica indicata")
    return Preview(title=f"Sessione · {line}", details=changes)


@tool("write", preview=_preview_update_set)
def update_session_set(session: Session, a: UpdateSetIn, frozen: dict):
    """Modifica una serie della SESSIONE (non del workout): segnala fatta/saltata, cambia ripetizioni, kg, obiettivo."""
    session_id = gym.session_of_set(session, a.set_id)
    undo = _snap_undo(session, session_id)
    return WriteResult(gym.update_set(session, a.set_id, a.model_dump(exclude={"set_id"}, exclude_none=True)), undo)


class SessionEditIn(BaseModel):
    session_id: str
    action: Literal["add_set", "remove_set", "add_exercise", "remove_exercise", "finish", "discard"]
    exercise_index: int | None = Field(None, ge=0, description="Posizione dell'esercizio nella sessione (add_set, remove_exercise)")
    set_id: str | None = Field(None, description="Per remove_set")
    exercise_id: str | None = Field(None, description="Per add_exercise (da search_exercises)")
    sets: int = Field(3, ge=1, le=20, description="Per add_exercise")
    reps: int | None = Field(None, ge=0, le=1000)
    weight_kg: float | None = Field(None, ge=0, le=1000)
    duration_s: int | None = Field(None, ge=0, le=86400)
    set_type: SetType = Field("normal", description="warmup per una serie di riscaldamento")
    position: int | None = Field(None, ge=0, description="Per add_exercise: dove inserirlo (default in fondo)")
    rpe: float | None = Field(None, ge=1, le=10, description="Per finish: fatica percepita")
    notes: str | None = Field(None, max_length=2000, description="Per finish")


def _preview_session_edit(session, a: SessionEditIn, emit) -> Preview:
    d = gym.session_dict(session, a.session_id)
    labels = {"add_set": "Aggiungi una serie", "remove_set": "Togli una serie", "add_exercise": "Aggiungi un esercizio",
              "remove_exercise": "Togli un esercizio", "finish": "Termina l'allenamento", "discard": "Scarta l'allenamento"}
    lines = []
    if a.action in ("add_set", "remove_exercise"):
        if a.exercise_index is None or a.exercise_index >= len(d["exercises"]):
            raise ToolError("exercise_index mancante o fuori dalla sessione")
        lines.append(d["exercises"][a.exercise_index]["name"])
    if a.action == "add_exercise":
        if not a.exercise_id:
            raise ToolError("exercise_id mancante")
        ex = gex.get_exercise(session, a.exercise_id)
        lines.append(f"{ex.name_it or ex.name_en}: {a.sets} serie" + (f" × {a.reps}" if a.reps else "") + (f" × {a.weight_kg:g} kg" if a.weight_kg else ""))
    if a.action == "remove_set":
        if not a.set_id:
            raise ToolError("set_id mancante")
        lines.append(_set_line(session, a.set_id)[1])
    if a.action == "finish":
        lines.append(f"{d['sets_done']}/{d['sets_total']} serie fatte · {d['volume_kg']:g} kg")
    return Preview(title=f"Sessione «{d['name']}» · {labels[a.action]}", details=lines)


@tool("write", preview=_preview_session_edit)
def edit_workout_session(session: Session, a: SessionEditIn, frozen: dict):
    """Modifica la SESSIONE di allenamento (mai il workout salvato): aggiungi/togli serie o esercizi (anche
    riscaldamento o stretching), termina o scarta l'allenamento."""
    undo = _snap_undo(session, a.session_id)
    if a.action == "add_set":
        out = gym.add_set(session, a.session_id, a.exercise_index, a.set_type, a.reps, a.weight_kg, a.duration_s)
    elif a.action == "remove_set":
        out = gym.remove_set(session, a.set_id)
    elif a.action == "add_exercise":
        out = gym.add_exercise(session, a.session_id, a.exercise_id, a.sets, a.reps, a.weight_kg, a.duration_s,
                               a.set_type, a.position)
    elif a.action == "remove_exercise":
        out = gym.remove_exercise(session, a.session_id, a.exercise_index)
    elif a.action == "finish":
        out = gym.finish_session(session, a.session_id, a.notes, a.rpe)
    else:
        out = gym.discard_session(session, a.session_id)
    return WriteResult(out, undo)


# ---------- scrittura: misure ed esercizi personalizzati ----------

class AddMeasIn(BaseModel):
    kind: Literal["weight", "body_fat", "neck", "shoulders", "chest", "waist", "hips", "arm_r", "arm_l", "forearm",
                  "thigh_r", "thigh_l", "calf"]
    value: float = Field(gt=0, lt=1000, description="kg per il peso, % per il grasso, cm per le circonferenze")
    ts: datetime | None = Field(None, description="Quando, ora locale. Default adesso")
    notes: str = ""


def _preview_add_meas(session, a: AddMeasIn, emit) -> Preview:
    label, unit = gym.MEASUREMENTS[a.kind]
    return Preview(title=f"Registra la misura: {label} {a.value:g} {unit}")


@tool("write", preview=_preview_add_meas)
def add_measurement(session: Session, a: AddMeasIn, frozen: dict):
    """Registra una misura corporea (peso, % grasso, circonferenze)."""
    m = gym.add_measurement(session, a.kind, a.value, a.ts, a.notes)
    return WriteResult(m, {"kind": "delete_measurement", "id": m["id"]})


class MeasIdIn(BaseModel):
    measurement_id: int


def _preview_del_meas(session, a: MeasIdIn, emit) -> Preview:
    m = gym.measurement_dict(gym.get_measurement(session, a.measurement_id))
    return Preview(title=f"Elimina la misura {m['label']} {m['value']:g} {m['unit']} del {m['local_time'][:10]}")


@tool("write", preview=_preview_del_meas)
def delete_measurement(session: Session, a: MeasIdIn, frozen: dict):
    """Elimina una misura corporea."""
    snap = gym.get_measurement(session, a.measurement_id).model_dump(mode="json")
    return WriteResult(gym.delete_measurement(session, a.measurement_id), {"kind": "restore_measurement", "snapshot": snap})


def _preview_custom_ex(session, a: gex.CustomExerciseIn, emit) -> Preview:
    return Preview(title=f"Crea l'esercizio personalizzato «{a.name}»",
                   details=[f"Muscoli: {', '.join(a.primary_muscles) or '—'}"] + ([f"Video: {a.video_url}"] if a.video_url else []))


@tool("write", preview=_preview_custom_ex)
def create_custom_exercise(session: Session, a: gex.CustomExerciseIn, frozen: dict):
    """Crea un esercizio personalizzato quando nella libreria non c'è (primary_muscles in inglese, es. chest, lats)."""
    e = gex.create_custom(session, a)
    return WriteResult(e, {"kind": "delete_exercise", "id": e["id"]})


# ---------- annullamento ----------

def _undo_delete_session(s, u):
    if s.get(gym.WorkoutSession, u["id"]):
        return gym.delete_session(s, u["id"])
    return {"deleted": u["id"]}


def _undo_delete_template(s, u):
    if s.get(WorkoutTemplate, u["id"]):
        return gym.delete_template(s, u["id"])
    return {"deleted": u["id"]}


UNDO.update({
    "restore_template": lambda s, u: gym.restore_template(s, u["snapshot"]),
    "delete_template": _undo_delete_template,
    "restore_session": lambda s, u: gym.restore_session(s, u["snapshot"]),
    "delete_session": _undo_delete_session,
    "restore_measurement": lambda s, u: gym.restore_measurement(s, u["snapshot"]),
    "delete_measurement": lambda s, u: gym.delete_measurement(s, u["id"]),
    "delete_exercise": lambda s, u: gex.delete_custom(s, u["id"]),
})


def active_session_prompt(session: Session) -> str:
    """Riga per il system prompt quando c'è un allenamento in corso."""
    act = gym.active_session(session)
    if not act:
        return ""
    d = gym.session_dict(session, act.id)
    cur = None
    for i, e in enumerate(d["exercises"]):
        for j, s in enumerate(e["sets"]):
            if s["status"] == "planned":
                cur = (i, e, j, s)
                break
        if cur:
            break
    where = (f"serie corrente: «{cur[1]['name']}» (exercise_index {cur[0]}), serie {cur[2] + 1}, set_id {cur[3]['id']}"
             if cur else "tutte le serie pianificate sono state fatte")
    return (f"\nALLENAMENTO IN CORSO: «{d['name']}» (session_id {d['id']}), {d['sets_done']}/{d['sets_total']} serie, {where}.\n"
            "Mentre è in corso, ogni richiesta di modificare l'allenamento (serie, ripetizioni, pesi, esercizi, riscaldamento, "
            "stretching) riguarda questa SESSIONE: usa update_session_set o edit_workout_session. I workout salvati "
            "(blueprint) non si possono modificare finché l'allenamento non è terminato.\n")
