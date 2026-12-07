"""Language model of the meals, through the assistant's providers (agent/providers).

The model chosen in Settings (ai_models.py), otherwise FOOD_MODEL_ID: an entry of agent_models.json (Gemini, Claude,
or an OpenAI-compatible server such as Ollama with a local model); without either, Gemini FOOD_LLM_MODEL. Every call is at temperature 0 when the provider
accepts it, and the answers that must be data come back as JSON following a schema.
"""
import json
import re

import httpx
from pydantic import BaseModel

from .. import config
from ..agent import registry
from ..agent.types import Msg, ProviderError, ToolSpec, Turn


class ModelUnavailable(RuntimeError):
    """The model cannot serve the request (overload, request limit, server error or unreachable), even after
    the retries: the analysis stops instead of carrying on with fallback steps."""


def entry() -> registry.ModelEntry:
    from .. import ai_models
    if model_id := ai_models.model_id() or config.FOOD_MODEL_ID:
        found = next((m for m in registry.load_models() if m.id == model_id), None)
        if found is not None:
            return found
        return registry.ModelEntry(id=model_id, label=model_id, provider="missing", model="")
    return registry.ModelEntry(id="food", label=f"Gemini ({config.FOOD_LLM_MODEL})", provider="gemini",
                               model=config.FOOD_LLM_MODEL, options={"temperature": 0.0})


def problem() -> str | None:
    """Why the meals model cannot be used, or None."""
    e = entry()
    if e.provider == "missing":
        return f"FOOD_MODEL_ID={e.id} non è in agent_models.json"
    if (p := e.problem()) is not None:
        return f"modello dei pasti {e.label}: {p}"
    return None


def label() -> str:
    e = entry()
    return e.model or e.label


def provider():
    return registry.get_provider(entry())


def schema(model: type[BaseModel]) -> dict:
    from ..agent.tools.registry import clean_schema       # lazy: the tools package imports the meals
    return clean_schema(model.model_json_schema())


def unavailable(e: Exception) -> ModelUnavailable | None:
    """The error translated into ModelUnavailable if the service cannot serve the request, otherwise None."""
    if isinstance(e, ModelUnavailable):
        return e
    if not isinstance(e, ProviderError) or not e.unavailable:
        return None
    name = entry().label
    if e.status is None:
        return ModelUnavailable(f"{name} non è raggiungibile. Controlla che il server del modello sia acceso.")
    if e.status == 429:
        return ModelUnavailable(f"Raggiunto il limite di richieste a {name}. Riprova tra qualche minuto.")
    if e.status in (503, 529):
        return ModelUnavailable(f"{name} è sovraccarico in questo momento. Riprova tra qualche minuto.")
    return ModelUnavailable(f"{name} non risponde (errore {e.status}). Riprova più tardi.")


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


def parse_json(text: str) -> dict | None:
    """The JSON object of an answer (also inside ```json fences), or None."""
    text = _FENCE.sub("", (text or "").strip())
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        text = text[start:end + 1]
    try:
        out = json.loads(text)
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def ask_json(prompt: str, out: type[BaseModel], system: str = "") -> dict:
    """One call without tools; the answer as a dict following the schema of `out` ({} if it is not JSON)."""
    turn: Turn = provider().complete(system or "Answer only with the requested JSON.",
                                     [Msg(role="user", text=prompt)], [], schema=schema(out))
    return parse_json(turn.text) or {}


def complete(system: str, messages: list[Msg], tools: list[ToolSpec], out: type[BaseModel] | None = None) -> Turn:
    """A step of a conversation with tools; the schema goes along only if the provider handles it with tools."""
    p = provider()
    sch = schema(out) if out is not None and (not tools or getattr(p, "schema_with_tools", False)) else None
    return p.complete(system, messages, tools, schema=sch)


# ---------- voice ----------

TRANSCRIBE_PROMPT = ("Trascrivi fedelmente questo audio in italiano. È la descrizione di un pasto: "
                     "rispondi solo con il testo trascritto, senza commenti.")


def transcription_problem() -> str | None:
    if config.TRANSCRIBE_BASE_URL or config.GEMINI_API_KEY:
        return None
    return "trascrizione non configurata: imposta TRANSCRIBE_BASE_URL (es. faster-whisper) o GEMINI_API_KEY"


def transcribe(audio: bytes, mime_type: str) -> str:
    """Voice note -> text: an OpenAI-compatible transcription server if configured, otherwise Gemini."""
    if config.TRANSCRIBE_BASE_URL:
        return _transcribe_openai(audio, mime_type)
    if not config.GEMINI_API_KEY:
        raise ModelUnavailable(transcription_problem())
    return _gemini_media(audio, mime_type, TRANSCRIBE_PROMPT)


def _gemini_media(data: bytes, mime_type: str, prompt: str, gemini: registry.ModelEntry | None = None) -> str:
    """One Gemini call (temperature 0; FOOD_LLM_MODEL unless an entry is given) on an audio or image file plus a
    prompt; the answer text."""
    from google.genai import errors, types

    from ..agent.providers.gemini import GeminiProvider
    gemini = gemini or registry.ModelEntry(id="food-media", label="Gemini", provider="gemini",
                                           model=config.FOOD_LLM_MODEL)
    g = registry.get_provider(gemini)
    assert isinstance(g, GeminiProvider)
    try:
        resp = g.client.models.generate_content(
            model=gemini.model,
            contents=[types.Part.from_bytes(data=data, mime_type=mime_type), prompt],
            config=types.GenerateContentConfig(temperature=0.0))
    except errors.APIError as e:
        err = ProviderError(f"Gemini: {e.message or e}", status=e.code)
        raise (unavailable(err) or err) from e
    return (resp.text or "").strip()


# ---------- photo ----------
# The photo becomes a text description of the meal, which then goes through the usual analysis (DB search and
# nutrition values) with the meals model. The photo model is chosen apart in Settings (Gemini or Claude through
# Claude Code); not chosen: the first Gemini of agent_models.json, or Gemini FOOD_LLM_MODEL.

CLAUDE_IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")


def _default_gemini() -> registry.ModelEntry:
    return registry.ModelEntry(id="food-photo", label=f"Gemini ({config.FOOD_LLM_MODEL})", provider="gemini",
                               model=config.FOOD_LLM_MODEL)


def photo_entries() -> list[registry.ModelEntry]:
    """The models that can describe the photos."""
    from ..ai_models import PHOTO_PROVIDERS
    out = [m for m in registry.load_models() if m.provider in PHOTO_PROVIDERS]
    return out if any(m.provider == "gemini" for m in out) else [_default_gemini(), *out]


def photo_entry(session=None) -> registry.ModelEntry:
    from .. import ai_models
    entries = photo_entries()
    chosen = ai_models.photo_model_id(session)
    return next((m for m in entries if m.id == chosen), None) or \
        next(m for m in entries if m.provider == "gemini")

PHOTO_PROMPT = """Guarda la foto di un pasto e descrivilo in italiano come lo scriverebbe una persona per registrarlo,
in una sola riga: ogni alimento con la quantità stimata in grammi (ml per le bevande, pezzi per frutta, uova e
simili), separati da virgole. Esempio: «120 g di pasta al pomodoro, 20 g di parmigiano, 1 mela».
- Stima porzioni realistiche dalle dimensioni del piatto e delle posate.
- Se si vedono confezioni o etichette, scrivi marca e prodotto (es. «125 g di yogurt greco Fage 0%»).
- Separa i condimenti visibili (olio, sugo, formaggio grattugiato) solo se sono evidenti.
- Rispondi solo con la descrizione, senza commenti. Se nella foto non c'è cibo, rispondi con una riga vuota.
{note}"""

PHOTO_NOTE = """
L'utente ha scritto questa nota: «{text}». Le quantità, i nomi e i dettagli che dà valgono più delle tue stime;
se indica una parte di ciò che si vede (es. «metà», «un terzo»), stima prima il totale e poi applica la frazione;
tieni all'inizio della riga, parola per parola, le indicazioni di tempo o di pasto (es. «ieri sera», «a pranzo»).
Restituisci la descrizione completa, che sostituisce la nota."""


def photo_problem() -> str | None:
    e = photo_entry()
    if (p := e.problem()) is not None:
        return f"modello delle foto {e.label}: {p}"
    return None


def describe_photo(image: bytes, mime_type: str, note: str = "") -> str:
    """Meal photo (plus an optional note of the user) -> a text description of the meal."""
    if (p := photo_problem()) is not None:
        raise ModelUnavailable(p)
    note = note.strip()
    prompt = PHOTO_PROMPT.format(note=PHOTO_NOTE.format(text=note) if note else "")
    e = photo_entry()
    if e.provider == "claude_code":
        if mime_type not in CLAUDE_IMAGE_TYPES:
            raise ValueError(f"formato {mime_type} non supportato da Claude (JPEG, PNG, GIF o WebP)")
        try:
            text = registry.get_provider(e).describe_image(image, mime_type, prompt)
        except ProviderError as err:
            raise (unavailable(err) or err) from err
    else:
        text = _gemini_media(image, mime_type, prompt, e)
    return " ".join(text.split())


_EXT = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3", "audio/wav": "wav",
        "audio/x-wav": "wav", "audio/aac": "aac"}


def _transcribe_openai(audio: bytes, mime_type: str, transport: httpx.BaseTransport | None = None) -> str:
    url = config.TRANSCRIBE_BASE_URL.rstrip("/") + "/audio/transcriptions"
    ext = _EXT.get((mime_type or "").split(";")[0].strip(), "webm")
    headers = {"Authorization": f"Bearer {config.TRANSCRIBE_API_KEY}"} if config.TRANSCRIBE_API_KEY else {}
    try:
        with httpx.Client(timeout=120, transport=transport, headers=headers) as c:
            resp = c.post(url, files={"file": (f"audio.{ext}", audio, mime_type or "application/octet-stream")},
                          data={"model": config.TRANSCRIBE_MODEL, "language": "it", "response_format": "json"})
    except httpx.HTTPError as e:
        raise ModelUnavailable(f"Server di trascrizione non raggiungibile su {url} ({e})") from e
    if resp.status_code >= 400:
        raise ModelUnavailable(f"Trascrizione non riuscita (errore {resp.status_code}): {resp.text[:200]}")
    try:
        return (resp.json().get("text") or "").strip()
    except ValueError:
        return resp.text.strip()
