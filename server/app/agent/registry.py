"""Registro dei modelli disponibili per l'assistente.

L'elenco sta in `data/agent_models.json` (facoltativo; senza file: Gemini e Claude, con le chiavi del .env).
Le chiavi non vanno mai nel JSON: ogni voce indica il NOME della variabile d'ambiente che la contiene.

    [{"id": "gemini", "label": "Gemini", "provider": "gemini", "model": "gemini-3.5-flash-lite",
      "api_key_env": "GEMINI_API_KEY", "allow_write": true, "tool_set": "full"}]

- provider: chiave di PROVIDERS qui sotto
- tool_set: "full" (anche query_sql) | "simple" (solo i tool specifici, per modelli piccoli)
- allow_write: false toglie del tutto i tool di scrittura
- provider "anthropic" (Claude): chiave in ANTHROPIC_API_KEY, se api_key_env non dice altro
- base_url: obbligatorio per "openai_compat" (Ollama, LM Studio, DeepSeek, OpenAI...); lì la chiave è facoltativa
"""
import json
import os
from dataclasses import dataclass, field
from typing import Callable

from .. import config
from .types import ProviderError


def _gemini(entry: "ModelEntry", api_key: str):
    from .providers.gemini import GeminiProvider
    return GeminiProvider(model=entry.model, api_key=api_key, **entry.options)


def _openai_compat(entry: "ModelEntry", api_key: str):
    from .providers.openai_compat import OpenAICompatProvider
    return OpenAICompatProvider(model=entry.model, base_url=entry.base_url, api_key=api_key, **entry.options)


def _anthropic(entry: "ModelEntry", api_key: str):
    from .providers.anthropic import AnthropicProvider
    return AnthropicProvider(model=entry.model, api_key=api_key, base_url=entry.base_url, **entry.options)


# provider -> factory(entry, api_key). Per aggiungerne uno: un modulo in providers/ e una riga qui.
PROVIDERS: dict[str, Callable] = {"gemini": _gemini, "openai_compat": _openai_compat, "anthropic": _anthropic}


@dataclass
class ModelEntry:
    id: str
    label: str
    provider: str
    model: str
    api_key_env: str | None = None
    base_url: str | None = None
    allow_write: bool = True
    tool_set: str = "full"
    options: dict = field(default_factory=dict)   # es. {"temperature": 0.2}

    def api_key(self) -> str:
        key = os.environ.get(self.api_key_env, "") if self.api_key_env else ""
        if not key and self.provider == "gemini":
            key = config.GEMINI_API_KEY
        if not key and self.provider == "anthropic":
            key = os.environ.get("ANTHROPIC_API_KEY", "")
        return key

    def problem(self) -> str | None:
        """Perché il modello non è utilizzabile, oppure None."""
        if self.provider not in PROVIDERS:
            return f"provider '{self.provider}' non supportato"
        if self.provider == "openai_compat" and not self.base_url:
            return "manca base_url (es. http://host.docker.internal:11434/v1)"
        if self.api_key_env and not self.api_key():
            return f"manca {self.api_key_env} nel file .env"
        if self.provider == "gemini" and not self.api_key():
            return "manca GEMINI_API_KEY nel file .env"
        if self.provider == "anthropic" and not self.api_key():
            return "manca ANTHROPIC_API_KEY nel file .env"
        return None

    def public(self) -> dict:
        return {"id": self.id, "label": self.label, "provider": self.provider, "model": self.model,
                "allow_write": self.allow_write, "tool_set": self.tool_set,
                "available": self.problem() is None, "problem": self.problem()}


def _default() -> list[ModelEntry]:
    return [ModelEntry(id="gemini", label=f"Gemini ({config.AGENT_MODEL})", provider="gemini",
                       model=config.AGENT_MODEL, api_key_env=None),
            ModelEntry(id="claude-opus", label="Claude Opus 5.5", provider="anthropic", model="claude-opus-5-5"),
            ModelEntry(id="claude-sonnet", label="Claude Sonnet 5.5", provider="anthropic", model="claude-sonnet-5-5")]


def load_models() -> list[ModelEntry]:
    path = config.AGENT_MODELS_FILE
    if not path.exists():
        return _default()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [ModelEntry(**e) for e in raw]
    except (ValueError, TypeError) as e:
        print(f"[agent] {path} non valido ({e}): uso il default")
        return _default()


def get_model(model_id: str | None) -> ModelEntry:
    models = load_models()
    entry = next((m for m in models if m.id == model_id), None) if model_id else \
        next((m for m in models if m.problem() is None), models[0])
    if entry is None:
        raise ProviderError(f"Modello '{model_id}' non configurato")
    return entry


_cache: dict[tuple, object] = {}


def get_provider(entry: ModelEntry):
    if problem := entry.problem():
        raise ProviderError(f"{entry.label}: {problem}")
    key = (entry.id, entry.provider, entry.model, entry.base_url, entry.api_key(), json.dumps(entry.options))
    if key not in _cache:
        _cache[key] = PROVIDERS[entry.provider](entry, entry.api_key())
    return _cache[key]
