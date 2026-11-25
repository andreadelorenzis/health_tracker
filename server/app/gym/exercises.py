"""Libreria esercizi: free-exercise-db (github.com/yuhonas/free-exercise-db, Unlicense / pubblico dominio).

Il JSON è nel repository (gym/data/exercises.json), così la tabella si popola da sola anche senza rete.
Le immagini arrivano tutte insieme al primo avvio come pacchetto (assets.py, EXERCISE_IMAGES_URL) in data/exercises/.
Se una manca ancora (pacchetto non configurato o in download) si scarica alla prima richiesta, sempre dallo
stesso commit di free-exercise-db da cui è fatto il pacchetto.
"""
import json
import os
import re
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlmodel import Session, func, select

from .. import config
from ..errors import NotFound, ServiceError
from .models import Exercise

DATA = Path(__file__).parent / "data"
# commit fisso: le immagini non cambiano se il repository di origine viene modificato (stesso del pacchetto)
IMAGES_COMMIT = "f00c92c7dcf1216a928a52c3706c7ce8e2f71ed5"
IMAGE_BASE = f"https://raw.githubusercontent.com/yuhonas/free-exercise-db/{IMAGES_COMMIT}/exercises/"
MAX_IMAGE_BYTES = 10 * 1024 * 1024

MUSCLES_IT = {
    "abdominals": "addominali", "abductors": "abduttori", "adductors": "adduttori", "biceps": "bicipiti",
    "calves": "polpacci", "chest": "petto", "forearms": "avambracci", "glutes": "glutei",
    "hamstrings": "femorali", "lats": "dorsali", "lower back": "lombari", "middle back": "dorso centrale",
    "neck": "collo", "quadriceps": "quadricipiti", "shoulders": "spalle", "traps": "trapezi",
    "triceps": "tricipiti",
}
EQUIPMENT_IT = {
    "barbell": "bilanciere", "dumbbell": "manubri", "cable": "cavi", "machine": "macchina",
    "body only": "corpo libero", "kettlebells": "kettlebell", "bands": "elastici", "medicine ball": "palla medica",
    "exercise ball": "fitball", "foam roll": "foam roller", "e-z curl bar": "bilanciere EZ", "other": "altro",
}
CATEGORY_IT = {
    "strength": "forza", "stretching": "stretching", "plyometrics": "pliometria", "powerlifting": "powerlifting",
    "olympic weightlifting": "pesistica olimpica", "strongman": "strongman", "cardio": "cardio",
}


# id -> (vecchio nome italiano, nuovo nome, alias per la ricerca)
RENAMED = {
    "Split_Squat_with_Dumbbells": ("Split squat con manubri", "Affondo bulgaro con manubri",
                                   "bulgaro, bulgarian split squat, split squat, affondi bulgari"),
    "Smith_Single-Leg_Split_Squat": ("Affondo bulgaro al multipower", "Affondo bulgaro al multipower",
                                     "bulgaro, bulgarian split squat, smith machine, affondi bulgari"),
}


def seed_exercises(session: Session) -> int:
    """Aggiunge gli esercizi del dataset che mancano e i nomi italiani nuovi (non tocca le modifiche fatte a mano)."""
    data = json.loads((DATA / "exercises.json").read_text(encoding="utf-8"))
    names_it = json.loads((DATA / "exercise_names_it.json").read_text(encoding="utf-8"))
    have = set(session.exec(select(Exercise.id)).all())
    # nomi italiani aggiunti in seguito: solo dove manca ancora (non tocca quelli modificati a mano)
    for e in session.exec(select(Exercise).where(Exercise.name_it == "", Exercise.id.in_(list(names_it)))).all():
        e.name_it = names_it[e.id]
        session.add(e)
    # nomi corretti: si cambiano solo se sono ancora quelli vecchi (non modificati a mano); alias solo se vuoti
    for ex_id, (old, new, aliases) in RENAMED.items():
        if (e := session.get(Exercise, ex_id)) is not None:
            if e.name_it in ("", old):
                e.name_it = new
            if not e.aliases:
                e.aliases = aliases
            session.add(e)
    added = 0
    for e in data:
        if e["id"] in have:
            continue
        session.add(Exercise(
            id=e["id"], name_en=e["name"], name_it=names_it.get(e["id"], ""), category=e.get("category") or "",
            primary_muscles=",".join(e.get("primaryMuscles") or []),
            secondary_muscles=",".join(e.get("secondaryMuscles") or []),
            equipment=e.get("equipment") or "", level=e.get("level") or "", mechanic=e.get("mechanic") or "",
            force=e.get("force") or "", instructions=json.dumps(e.get("instructions") or [], ensure_ascii=False),
            images=json.dumps(e.get("images") or [])))
        added += 1
    session.commit()
    return added


def exercise_dict(e: Exercise, full: bool = False) -> dict:
    out = {
        "id": e.id, "name": e.name_it or e.name_en, "name_en": e.name_en, "name_it": e.name_it,
        "category": e.category, "category_it": CATEGORY_IT.get(e.category, e.category),
        "primary_muscles": [m for m in e.primary_muscles.split(",") if m],
        "secondary_muscles": [m for m in e.secondary_muscles.split(",") if m],
        "equipment": e.equipment, "equipment_it": EQUIPMENT_IT.get(e.equipment, e.equipment),
        "level": e.level, "images": len(json.loads(e.images or "[]")), "is_custom": e.is_custom,
    }
    out["muscles_it"] = [MUSCLES_IT.get(m, m) for m in out["primary_muscles"]]
    if full:
        out.update(instructions=json.loads(e.instructions or "[]"), mechanic=e.mechanic, force=e.force,
                   aliases=e.aliases, notes=e.notes, video_url=e.video_url,
                   video_search=f"https://www.youtube.com/results?search_query={urllib.parse.quote((e.name_en or e.name_it) + ' exercise')}")
    return out


def get_exercise(session: Session, exercise_id: str) -> Exercise:
    e = session.get(Exercise, exercise_id)
    if not e:
        raise NotFound(f"Esercizio '{exercise_id}' non trovato")
    return e


def search_exercises(session: Session, q: str = "", muscle: str = "", equipment: str = "", category: str = "",
                     limit: int = 50) -> list[dict]:
    query = select(Exercise)
    if q:
        for word in q.strip().lower().split():
            like = f"%{word}%"
            query = query.where(or_(func.lower(Exercise.name_it).like(like), func.lower(Exercise.name_en).like(like),
                                    func.lower(Exercise.aliases).like(like), func.lower(Exercise.id).like(like)))
    if muscle:
        # accetta anche il nome italiano del muscolo
        en = next((k for k, v in MUSCLES_IT.items() if v == muscle.lower()), muscle.lower())
        query = query.where(Exercise.primary_muscles.like(f"%{en}%"))
    if equipment:
        en = next((k for k, v in EQUIPMENT_IT.items() if v == equipment.lower()), equipment.lower())
        query = query.where(Exercise.equipment == en)
    if category:
        query = query.where(Exercise.category == category)
    # prima quelli con il nome italiano (i più comuni), poi in ordine alfabetico
    rows = session.exec(query.order_by((Exercise.name_it == "").asc(), Exercise.is_custom.desc(),
                                       func.coalesce(func.nullif(Exercise.name_it, ""), Exercise.name_en))
                        .limit(limit)).all()
    return [exercise_dict(e) for e in rows]


class CustomExerciseIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    category: str = Field("strength", max_length=40)
    primary_muscles: list[str] = Field(default_factory=list, max_length=6)
    equipment: str = Field("", max_length=40)
    notes: str = Field("", max_length=1000)
    video_url: str = Field("", max_length=500, pattern=r"^(https?://.*)?$")


def create_custom(session: Session, data: CustomExerciseIn) -> dict:
    slug = re.sub(r"[^a-z0-9]+", "-", data.name.lower()).strip("-")[:40]
    e = Exercise(id=f"custom-{slug}-{uuid.uuid4().hex[:6]}", name_it=data.name, category=data.category,
                 primary_muscles=",".join(data.primary_muscles), equipment=data.equipment, notes=data.notes,
                 video_url=data.video_url, is_custom=True)
    session.add(e)
    session.commit()
    return exercise_dict(e, full=True)


def update_exercise(session: Session, exercise_id: str, changes: dict) -> dict:
    """Si possono cambiare nome italiano, alias, note e link al video anche degli esercizi del dataset."""
    e = get_exercise(session, exercise_id)
    for k in ("name_it", "aliases", "notes", "video_url"):
        if k in changes and changes[k] is not None:
            if k == "video_url" and changes[k] and not str(changes[k]).startswith(("http://", "https://")):
                raise ServiceError("Il link al video deve iniziare con http:// o https://")
            setattr(e, k, str(changes[k])[:1000])
    session.add(e)
    session.commit()
    return exercise_dict(e, full=True)


def delete_custom(session: Session, exercise_id: str) -> dict:
    e = get_exercise(session, exercise_id)
    if not e.is_custom:
        raise ServiceError("Si possono eliminare solo gli esercizi personalizzati")
    session.delete(e)
    session.commit()
    return {"deleted": exercise_id}


def image_path(session: Session, exercise_id: str, n: int) -> Path:
    """File dell'immagine n dell'esercizio, scaricato e messo in cache alla prima richiesta."""
    images = json.loads(get_exercise(session, exercise_id).images or "[]")
    if not 0 <= n < len(images):
        raise NotFound("Immagine non trovata")
    rel = images[n]
    if ".." in rel or rel.startswith(("/", "\\")):
        raise NotFound("Immagine non valida")
    path = config.DATA_DIR / "exercises" / rel
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with urllib.request.urlopen(IMAGE_BASE + urllib.parse.quote(rel), timeout=10) as r:
                data = r.read(MAX_IMAGE_BYTES + 1)
        except OSError as e:
            raise NotFound(f"Immagine non disponibile (serve internet la prima volta): {e}") from e
        if len(data) > MAX_IMAGE_BYTES:
            raise NotFound("Immagine troppo grande")
        # file temporaneo + rename: un'interruzione non lascia un'immagine troncata in cache
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    return path
