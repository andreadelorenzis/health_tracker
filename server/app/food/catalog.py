"""Catalogo personale (SQLite): integratori e alimenti abituali."""
from sqlmodel import Session, select

from ..models import CatalogItem

SEED = [
    CatalogItem(name="Creatina monoidrato", aliases="creatina, creatine", default_unit="g"),
    CatalogItem(name="Omega 3", aliases="omega-3, olio di pesce, fish oil", default_unit="capsule",
                calories_100g=900, fat_100g=100, notes="1 capsula ≈ 1 g"),
    CatalogItem(name="Vitamina D3", aliases="vitamina d, d3, colecalciferolo", default_unit="UI"),
    CatalogItem(name="Magnesio", aliases="magnesio citrato, magnesium", default_unit="mg"),
    CatalogItem(name="Caffeina", aliases="caffeine", default_unit="mg"),
]


def seed_catalog(session: Session):
    for item in SEED:
        session.add(CatalogItem(**item.model_dump(exclude={"id"})))
    session.commit()


def _terms(item: CatalogItem) -> list[str]:
    return [t.strip().casefold() for t in [item.name, *item.aliases.split(",")] if t.strip()]


def search_catalog(session: Session, query: str) -> list[dict]:
    """Voci del catalogo il cui nome/alias è contenuto nella ricerca o la contiene."""
    q = query.strip().casefold()
    if not q:
        return []
    hits = [i for i in session.exec(select(CatalogItem)).all()
            if any(t in q or q in t for t in _terms(i))]
    return [catalog_row(i) for i in hits]


def catalog_row(i: CatalogItem) -> dict:
    """Stesso formato delle righe TiDB, più i campi che servono all'AI."""
    return {
        "id": f"catalog:{i.id}", "source": "catalog", "kind": i.kind,
        "name": i.name, "brand": "", "default_unit": i.default_unit, "default_amount": i.default_amount or None,
        "notes": i.notes, "food_group": i.food_group or None,
        "calories_100g": i.calories_100g, "protein_100g": i.protein_100g,
        "carbs_100g": i.carbs_100g, "fat_100g": i.fat_100g, "fiber_100g": i.fiber_100g,
    }
