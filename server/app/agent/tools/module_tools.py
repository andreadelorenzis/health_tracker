"""Tools for the optional modules (app/modules.py): read them and turn them on or off, with confirmation and undo."""
from pydantic import BaseModel
from sqlmodel import Session

from ... import modules
from .registry import Preview, ToolError, WriteResult, tool
from .write import UNDO


class NoArgs(BaseModel):
    pass


@tool("read")
def list_modules(session: Session, a: NoArgs):
    """The app modules (activities, runs, gym, sleep, food) and which ones are on. A module that is off disappears from menu and
    dashboard and its tools are not available; the data stays."""
    return modules.state(session)


def _preview_set_modules(session: Session, a: modules.ModulesIn, emit) -> Preview:
    bad = [m for m in a.enabled if m not in modules.MODULES]
    if bad:
        raise ToolError(f"Moduli sconosciuti: {', '.join(bad)}. Validi: {', '.join(modules.MODULES)}")
    before, after = set(modules.enabled(session)), set(a.enabled)
    if before == after:
        raise ToolError("I moduli sono già così")
    lines = [f"Accendi: {modules.MODULES[m]}" for m in modules.MODULES if m in after - before]
    lines += [f"Spegni: {modules.MODULES[m]}" for m in modules.MODULES if m in before - after]
    lines.append("I dati restano; un modulo spento sparisce da menu e dashboard e i suoi tool non sono più disponibili.")
    return Preview(title="Cambia i moduli attivi", details=lines)


@tool("write", preview=_preview_set_modules)
def set_modules(session: Session, a: modules.ModulesIn, frozen: dict):
    """Turns the app modules on or off: `enabled` is the FULL list of modules to keep on (activities,
    runs, gym, sleep, food). Read the current ones first with list_modules."""
    before = modules.enabled(session)
    modules.save(session, a.enabled)
    return WriteResult(modules.state(session), {"kind": "restore_modules", "enabled": before})


UNDO["restore_modules"] = lambda s, u: modules.save(s, u["enabled"])
