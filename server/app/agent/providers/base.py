"""Provider interface.

To add a provider (Claude, OpenAI-compatible for Ollama/LM Studio/DeepSeek...) all it takes is a
class with `complete` that converts from/to the neutral types, registered in `agent/registry.py`.
"""
from typing import Protocol

from ..types import Msg, ToolSpec, Turn


class Provider(Protocol):
    # True if the provider can constrain the answer to a JSON Schema in the same call that offers tools
    schema_with_tools: bool

    def complete(self, system: str, messages: list[Msg], tools: list[ToolSpec],
                 schema: dict | None = None) -> Turn:
        """schema: JSON Schema (without $ref) that the final text answer must follow, as JSON."""
        ...
