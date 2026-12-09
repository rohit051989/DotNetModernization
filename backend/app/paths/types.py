"""The path types and statuses (path_categories.json) and the categories (docs/38-PATH-CLASSIFICATION.md Parts B and
I): read by the rules, the validation, the LLM step and its answer check, the API and the UI, so a name is never
written twice. PENDING ("Not categorised yet") is not a category: it marks a path the LLM has not categorised.

The categories are catalog data: the decision item's (hardcoded-windows-path) `categories`, edited in the Catalog.
`refresh(db)` loads them from the database; every entry point that reads them calls it first. Until then (and where
the item has none) they are the item's factory default in catalog_items.yaml."""
import json
from functools import lru_cache
from pathlib import Path

import yaml

FILE = Path(__file__).with_name("path_categories.json")
SEED_FILE = Path(__file__).resolve().parents[1] / "seed" / "data" / "catalog_items.yaml"
_catalog: list[dict] | None = None
REVIEW = "REVIEW"
PENDING = "PENDING"                 # not categorised yet: the LLM decides the category (docs/38 Part F)
STATUSES = ("PASS", "FAIL", "REVIEW")
METHODS = ("rule", "llm", "review", "pending")


@lru_cache(maxsize=1)
def catalogue() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


def path_types() -> list[dict]:
    return catalogue()["pathTypes"]


@lru_cache(maxsize=1)
def factory_categories() -> tuple:
    """The decision item's categories as catalog_items.yaml seeds them."""
    seed = yaml.safe_load(SEED_FILE.read_text(encoding="utf-8"))
    items = seed["items"] if isinstance(seed, dict) else seed
    item = next(i for i in items if i["id"] == catalogue()["decisionItem"])
    return tuple(item.get("categories") or [])


def refresh(db) -> list[dict]:
    """Loads the decision item's categories from the catalog (falls back to the factory default when the item has
    none, or is not in the database yet)."""
    global _catalog
    from app import models

    item = db.get(models.CatalogItem, decision_item())
    _catalog = list(item.categories) if item is not None and item.categories else None
    return categories()


def categories() -> list[dict]:
    return list(_catalog) if _catalog is not None else [dict(c) for c in factory_categories()]


def category_ids() -> list[str]:
    return [c["id"] for c in categories()]


def category_names() -> dict[str, str]:
    return {c["id"]: c["name"] for c in categories()}


def allowed_decisions(category: str, all_ids: list[str]) -> list[str]:
    """The target decisions a category offers, among `all_ids` (the live ones): its own list, or all of them when it
    names none (38-PATH-CLASSIFICATION.md Part I)."""
    own = next((c.get("resolutions") or [] for c in categories() if c["id"] == category), [])
    return [i for i in own if i in all_ids] or list(all_ids)


def decision_needed(category: str) -> bool:
    """False for a category with no choice to make (the path stays as it is): no decision is recorded for it."""
    return next((c.get("decision_needed", True) for c in categories() if c["id"] == category), True)


def default_decision(category: str) -> str | None:
    """The decision a category takes by default (its one right answer), or None: a person decides."""
    return next((c.get("default_resolution") for c in categories() if c["id"] == category), None)


def review() -> dict:
    """REVIEW: the rules' answer when nothing proves the purpose. Not a category to decide on: the LLM decides."""
    return catalogue()["review"]


def pending() -> dict:
    return catalogue()["pending"]


def display_names() -> dict[str, str]:
    """Every category's name, and "Not categorised yet" for a path the LLM has not categorised."""
    return {**category_names(), PENDING: pending()["name"], REVIEW: review()["name"]}


def decision_item() -> str:
    """The catalog item whose resolutions are the per-category decisions (one item plus one category is one
    decision)."""
    return catalogue()["decisionItem"]


def recommendation_of(category: str) -> str:
    if category == PENDING:
        return pending()["recommendation"]
    return next((c["recommendation"] for c in categories() if c["id"] == category), review()["recommendation"])


def path_type_ids() -> list[str]:
    return [t["id"] for t in path_types()]


def path_type_names() -> dict[str, str]:
    return {t["id"]: t["name"] for t in path_types()}
