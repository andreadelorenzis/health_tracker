"""Registro dei tool: lo usano l'agent loop e, in futuro, il server MCP.

Un tool di lettura è `fn(session, args) -> risultato`.
Un tool di scrittura ha due fasi, perché ogni scrittura va confermata dall'utente:
  - `preview(session, args, emit) -> Preview`: controlla che si possa fare e descrive cosa succederà,
    senza toccare il DB. Può "congelare" argomenti calcolati (es. le voci analizzate di un pasto),
    così alla conferma si esegue esattamente ciò che l'utente ha visto.
  - `fn(session, args) -> WriteResult`: esegue e dice come annullare.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, ValidationError

from ..types import ToolSpec


class ToolError(Exception):
    """Errore da restituire al modello come testo (può correggersi e riprovare)."""


@dataclass
class Preview:
    title: str                                   # "Elimina il pasto del 12/11 alle 08:30"
    details: Any = None                          # dati mostrati nella card
    args: dict | None = None                     # argomenti congelati (se diversi da quelli del modello)


@dataclass
class WriteResult:
    result: Any                                  # restituito al modello
    undo: dict | None = None                     # {"kind": ..., ...} gestito da tools.write.UNDO


@dataclass
class Tool:
    name: str
    description: str
    kind: Literal["read", "write"]
    input_model: type[BaseModel]
    fn: Callable
    simple: bool = True                          # incluso nel tool_set "simple" (modelli piccoli)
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
    """Registra la funzione come tool. Nome = nome della funzione, descrizione = docstring,
    input = l'annotazione del secondo parametro (un modello Pydantic)."""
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
    """I tool disponibili, senza quelli dei moduli spenti (app/modules.py)."""
    from ... import modules
    on = modules.enabled()
    return [t for t in TOOLS.values()
            if (allow_write or t.kind == "read") and (tool_set == "full" or t.simple) and modules.tool_on(t.name, on)]


def clean_schema(schema: dict) -> dict:
    """JSON Schema autonomo: risolve i $ref e toglie i "title" (inutili e confondono i modelli piccoli)."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                target = defs[node["$ref"].split("/")[-1]]
                return walk({**target, **{k: v for k, v in node.items() if k != "$ref"}})
            # campo opzionale: anyOf [X, null] con default null -> X (basta non passarlo)
            any_of = node.get("anyOf")
            if any_of and len(any_of) == 2 and {"type": "null"} in any_of and node.get("default", 0) is None:
                inner = next(x for x in any_of if x != {"type": "null"})
                rest = {k: v for k, v in node.items() if k not in ("anyOf", "default")}
                return walk({**inner, **rest})
            # "title" come stringa è un'annotazione; come dict è un campo che si chiama title
            return {k: walk(v) for k, v in node.items()
                    if k != "$defs" and not (k == "title" and isinstance(v, str))}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node
    out = walk(schema)
    out.setdefault("properties", {})
    return out
