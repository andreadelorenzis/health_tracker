"""Formato neutro dei messaggi: il loop e il DB conoscono solo questo, mai il formato di un provider."""
from dataclasses import asdict, dataclass, field
from typing import Any, Literal


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict
    meta: dict = field(default_factory=dict)     # dati opachi del provider (es. thought_signature di Gemini)


@dataclass
class Msg:
    role: Literal["user", "assistant", "tool"]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    # solo per role="tool": risposta alla chiamata tool_call_id del tool `name`
    tool_call_id: str | None = None
    name: str | None = None
    result: Any = None
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Msg":
        return cls(**{**d, "tool_calls": [ToolCall(**c) for c in d.get("tool_calls") or []]})


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict                             # JSON Schema senza $ref
    kind: Literal["read", "write"] = "read"


@dataclass
class Turn:
    """Risposta del modello a una chiamata."""
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)    # {"input": n, "output": n}
    meta: dict = field(default_factory=dict)


class ProviderError(Exception):
    pass
