"""Interfaccia dei provider.

Per aggiungere un provider (Claude, OpenAI-compatibile per Ollama/LM Studio/DeepSeek...) basta una
classe con `complete` che converta da/verso i tipi neutri, registrata in `agent/registry.py`.
"""
from typing import Protocol

from ..types import Msg, ToolSpec, Turn


class Provider(Protocol):
    def complete(self, system: str, messages: list[Msg], tools: list[ToolSpec]) -> Turn: ...
