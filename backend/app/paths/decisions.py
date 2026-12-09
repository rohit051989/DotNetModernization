"""The target decision for each category of hardcoded path, and for single paths (docs/38-PATH-CLASSIFICATION.md
Part I): one catalog item (path_categories.json `decisionItem`, hardcoded-windows-path) plus one category is one
decision. They are the engagement's usual item decisions (engagement_decisions) carrying a category, and for an
exception a path, recorded through the usual decision flow (app.routers.item_decisions: resolution, rationale,
approver, status pending / in review / approved, superseded history).

A category decides by default only where there is one right answer (its `default_resolution` in the catalog: File
Read, File Write, Library / Assembly, Executable); every other category has no decision until the engagement records
one. A path takes its own decision when it has one, else its category's.
"""
import datetime
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app import models
from app.paths import types


@dataclass(frozen=True)
class Decision:
    category: str | None
    resolution_id: str | None
    resolution_name: str | None
    source: str                       # "path" (the path's own), "category", "default" (the catalog's), or "none"
    status: str | None = None         # pending, in_review, approved
    decision_id: str | None = None
    rationale: str | None = None
    approver_name: str | None = None
    approver_role: str | None = None
    decision_date: datetime.date | None = None
    version: int = 0


NONE = Decision(None, None, None, "none")


def options(db: Session) -> list[models.ItemResolution]:
    """The decision item's live resolutions: what an engagement may choose from."""
    return (db.query(models.ItemResolution)
            .filter(models.ItemResolution.item_id == types.decision_item(), models.ItemResolution.status == "active",
                    models.ItemResolution.deleted_at.is_(None))
            .order_by(models.ItemResolution.id).all())


def _decision(row: models.EngagementDecision, names: dict[str, str], source: str) -> Decision:
    return Decision(row.category, row.resolution_id, names.get(row.resolution_id) if row.resolution_id else None,
                    source, row.status, str(row.id), row.rationale, row.approver_name, row.approver_role,
                    row.decision_date, row.version)


def for_engagement(db: Session, engagement_id: str | None) -> tuple[dict[str, Decision], dict[tuple[str, str], Decision]]:
    """(per category, per path (file, value)): the engagement's live decisions; a category without one is NONE."""
    types.refresh(db)
    names = {r.id: r.name for r in options(db)}
    rows = []
    if engagement_id:
        rows = (db.query(models.EngagementDecision)
                .filter(models.EngagementDecision.engagement_id == engagement_id,
                        models.EngagementDecision.item_id == types.decision_item(),
                        models.EngagementDecision.status != "superseded",
                        models.EngagementDecision.category.isnot(None)).all())
    by_category = {c: _default(c, names) for c in types.category_ids()}
    by_path: dict[tuple[str, str], Decision] = {}
    for row in rows:
        if row.path_file is None:
            by_category[row.category] = _decision(row, names, "category")
        else:
            by_path[(row.path_file, row.path_value)] = _decision(row, names, "path")
    return by_category, by_path


def _default(category: str, names: dict[str, str]) -> Decision:
    """The category's decision by default (the catalog's `default_resolution`), or NONE: a person decides."""
    default = types.default_decision(category)
    if not default:
        return NONE
    return Decision(category, default, names.get(default, default), "default")


def target(by_category: dict[str, Decision], by_path: dict[tuple[str, str], Decision], file_path: str, value: str,
           category: str) -> Decision:
    """A path's target decision: its own, else its category's, else none."""
    return by_path.get((file_path, value)) or by_category.get(category) or NONE
