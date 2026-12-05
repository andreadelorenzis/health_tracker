"""Metric catalog: label, unit, category and how to aggregate them per day."""
from dataclasses import dataclass


@dataclass(frozen=True)
class MetricInfo:
    key: str
    label: str
    unit: str
    category: str
    agg: str = "avg"            # daily aggregation: avg | sum | last | max | min
    daily: bool = False         # one value per day: ts is already the local day
    decimals: int = 0


_M = MetricInfo
CATALOG: dict[str, MetricInfo] = {m.key: m for m in [
    # heart
    _M("heart_rate", "Frequenza cardiaca", "bpm", "Cuore"),
    _M("resting_hr", "FC a riposo", "bpm", "Cuore", "last", True, 1),
    _M("sleeping_hr", "FC media nel sonno", "bpm", "Cuore", "last", True),
    _M("hrv_rmssd", "Variabilità cardiaca (RMSSD)", "ms", "Cuore"),
    _M("hrv_sdnn", "Variabilità cardiaca (SDNN)", "ms", "Cuore"),
    _M("sleeping_hrv", "HRV media nel sonno", "ms", "Cuore", "last", True),
    _M("exercise_max_hr", "FC massima in allenamento", "bpm", "Cuore", "max"),
    _M("hr_recovery", "Recupero della FC dopo l'allenamento (2 min)", "bpm", "Cuore", "max"),
    _M("blood_oxygen", "Ossigeno nel sangue", "%", "Cuore", decimals=1),
    _M("blood_pressure_systolic", "Pressione sistolica", "mmHg", "Cuore"),
    _M("blood_pressure_diastolic", "Pressione diastolica", "mmHg", "Cuore"),
    # activity
    _M("steps", "Passi", "passi", "Attività", "sum", True),
    _M("steps_10min", "Passi (ogni 10 minuti)", "passi", "Attività", "sum"),
    _M("distance_day", "Distanza giornaliera", "m", "Attività", "sum", True),
    _M("floors", "Piani saliti", "piani", "Attività", "sum", True),
    _M("active_time_min", "Tempo attivo", "min", "Attività", "sum", True),
    _M("exercise_time_min", "Tempo di allenamento", "min", "Attività", "sum", True),
    _M("active_calories", "Calorie attive", "kcal", "Attività", "sum", True),
    _M("rest_calories", "Calorie a riposo", "kcal", "Attività", "sum", True),
    _M("activity_score", "Punteggio attività giornaliera", "", "Attività", "last", True),
    _M("movement", "Livello di movimento", "", "Attività", decimals=1),
    # body
    _M("weight", "Peso", "kg", "Corpo", "last", decimals=1),
    _M("height", "Altezza", "cm", "Corpo", "last", decimals=1),
    _M("body_fat", "Grasso corporeo", "%", "Corpo", "last", decimals=1),
    _M("body_fat_mass", "Massa grassa", "kg", "Corpo", "last", decimals=1),
    _M("skeletal_muscle_mass", "Massa muscolare scheletrica", "kg", "Corpo", "last", decimals=1),
    _M("muscle_mass", "Massa muscolare", "kg", "Corpo", "last", decimals=1),
    _M("fat_free_mass", "Massa magra", "kg", "Corpo", "last", decimals=1),
    _M("total_body_water", "Acqua corporea", "kg", "Corpo", "last", decimals=1),
    _M("bmi", "Indice di massa corporea", "", "Corpo", "last", decimals=1),
    _M("basal_metabolic_rate", "Metabolismo basale", "kcal", "Corpo", "last"),
    _M("skin_temperature", "Temperatura cutanea", "°C", "Corpo", decimals=1),
    _M("body_temperature", "Temperatura corporea", "°C", "Corpo", decimals=1),
    _M("blood_glucose", "Glicemia", "mg/dL", "Corpo"),
    _M("water_intake", "Acqua bevuta", "ml", "Corpo", "sum"),
    # sleep and recovery
    _M("respiratory_rate", "Frequenza respiratoria nel sonno", "atti/min", "Sonno e recupero", decimals=1),
    _M("energy_score", "Punteggio energia", "", "Sonno e recupero", "last", True),
    _M("energy_activity_score", "Energia: componente attività", "", "Sonno e recupero", "last", True),
    _M("energy_sleeping_hr_score", "Energia: componente FC nel sonno", "", "Sonno e recupero", "last", True),
    _M("ages_index", "Indice AGEs", "", "Sonno e recupero", "last", True),
]}

CATEGORIES = ["Cuore", "Attività", "Corpo", "Sonno e recupero", "Altro"]


def info(key: str) -> MetricInfo:
    return CATALOG.get(key) or MetricInfo(key, key.replace("_", " ").capitalize(), "", "Altro", decimals=1)
