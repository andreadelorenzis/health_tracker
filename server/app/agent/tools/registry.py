"""Tool registry: used by the agent loop and the MCP server.

A read tool is `fn(session, args) -> result`.
A write tool has two phases, because every write must be confirmed by the user:
  - `preview(session, args, emit) -> Preview`: checks that it can be done and describes what will happen,
    without touching the DB. It can "freeze" computed arguments (e.g. the analyzed items of a meal),
    so on confirmation exactly what the user saw is executed.
  - `fn(session, args) -> WriteResult`: executes and says how to undo.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, ValidationError

from ..types import ToolSpec


class ToolError(Exception):
    """Error to return to the model as text (it can correct itself and retry)."""


@dataclass
class Preview:
    title: str                                   # "Delete the meal of 12/11 at 08:30"
    details: Any = None                          # data shown in the card
    args: dict | None = None                     # frozen arguments (if different from the model's)


@dataclass
class WriteResult:
    result: Any                                  # returned to the model
    undo: dict | None = None                     # {"kind": ..., ...} handled by tools.write.UNDO


@dataclass
class Tool:
    name: str
    description: str
    kind: Literal["read", "write"]
    input_model: type[BaseModel]
    fn: Callable
    simple: bool = True                          # included in the "simple" tool_set (small models)
    preview: Callable | None = None
    schema: dict = field(default_factory=dict)

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.schema, self.kind)

    def validate(self, args: dict) -> BaseModel:
        try:
            return self.input_model.model_validate(args or {})
        except ValidationError as e:
            errs = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'args'}: {x['msg']}" for x in e.errors()[:5])
            raise ToolError(f"Argomenti non validi: {errs}") from e


TOOLS: dict[str, Tool] = {}


def tool(kind: Literal["read", "write"] = "read", *, simple: bool = True, preview: Callable | None = None):
    """Registers the function as a tool. Name = function name, description = docstring,
    input = the annotation of the second parameter (a Pydantic model)."""
    def deco(fn):
        import inspect
        params = list(inspect.signature(fn).parameters.values())
        model = params[1].annotation
        t = Tool(name=fn.__name__, description=inspect.cleandoc(fn.__doc__ or ""), kind=kind,
                 input_model=model, fn=fn, simple=simple, preview=preview,
                 schema=clean_schema(model.model_json_schema()))
        if kind == "write" and preview is None:
            raise ValueError(f"Il tool di scrittura {t.name} deve avere una preview")
        TOOLS[t.name] = t
        return fn
    return deco


def specs(tool_set: str = "full", allow_write: bool = True) -> list[ToolSpec]:
    return [t.spec() for t in allowed(tool_set, allow_write)]


def allowed(tool_set: str = "full", allow_write: bool = True) -> list[Tool]:
    """The available tools, without those of disabled modules (app/modules.py) and, without LIBREMEAL_URL,
    the libremeal_* ones."""
    from ... import libremeal, modules
    on = modules.enabled()
    lm = libremeal.enabled()
    return [t for t in TOOLS.values()
            if (allow_write or t.kind == "read") and (tool_set == "full" or t.simple) and modules.tool_on(t.name, on)
            and (lm or not t.name.startswith("libremeal_"))]


def clean_schema(schema: dict) -> dict:
    """Standalone JSON Schema: resolves the $refs and drops the "title"s (useless, and they confuse small models)."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                target = defs[node["$ref"].split("/")[-1]]
                return walk({**target, **{k: v for k, v in node.items() if k != "$ref"}})
            # optional field: anyOf [X, null] with default null -> X (just do not pass it)
            any_of = node.get("anyOf")
            if any_of and len(any_of) == 2 and {"type": "null"} in any_of and node.get("default", 0) is None:
                inner = next(x for x in any_of if x != {"type": "null"})
                rest = {k: v for k, v in node.items() if k not in ("anyOf", "default")}
                return walk({**inner, **rest})
            # "title" as a string is an annotation; as a dict it is a field called title
            return {k: walk(v) for k, v in node.items()
                    if k != "$defs" and not (k == "title" and isinstance(v, str))}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node
    out = walk(schema)
    out.setdefault("properties", {})
    return out
