"""Neutral message format: the loop and the DB only know this, never a provider's format."""
from dataclasses import asdict, dataclass, field
from typing import Any, Literal


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict
    meta: dict = field(default_factory=dict)     # opaque provider data (e.g. Gemini thought_signature)


@dataclass
class Msg:
    role: Literal["user", "assistant", "tool"]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    # only for role="tool": response to the call tool_call_id of tool `name`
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
    parameters: dict                             # JSON Schema without $ref
    kind: Literal["read", "write"] = "read"


@dataclass
class Turn:
    """Model response to a call."""
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)    # {"input": n, "output": n}
    meta: dict = field(default_factory=dict)


class ProviderError(Exception):
    """status: HTTP code of the provider's answer; None if the server could not be reached at all."""

    def __init__(self, message: str, status: int | None = 0):
        super().__init__(message)
        self.status = status

    @property
    def unavailable(self) -> bool:
        """The service cannot serve the request right now (overload, limits, server error, unreachable)."""
        return self.status is None or self.status == 429 or self.status >= 500
