"""Tool dei moduli attivabili (app/modules.py): leggerli e accenderli o spegnerli, con conferma e annulla."""
from pydantic import BaseModel
from sqlmodel import Session

from ... import modules
from .registry import Preview, ToolError, WriteResult, tool
from .write import UNDO


class NoArgs(BaseModel):
    pass


@tool("read")
def list_modules(session: Session, a: NoArgs):
    """I moduli dell'app (activities, runs, gym, sleep, food) e quali sono accesi. Un modulo spento sparisce da menu e
    dashboard e i suoi tool non sono disponibili; i dati restano."""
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
    """Accende o spegne i moduli dell'app: `enabled` è l'elenco COMPLETO dei moduli da tenere accesi (activities,
    runs, gym, sleep, food). Leggi prima quelli attuali con list_modules."""
    before = modules.enabled(session)
    modules.save(session, a.enabled)
    return WriteResult(modules.state(session), {"kind": "restore_modules", "enabled": before})


UNDO["restore_modules"] = lambda s, u: modules.save(s, u["enabled"])
