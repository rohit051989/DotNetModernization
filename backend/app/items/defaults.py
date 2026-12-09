"""Exactly one default resolution per active item.

uq_item_resolutions_one_default gives at most one live default; the deferred
constraint trigger trg_item_resolutions_one_default (migration b3e1c7a2d9f4)
gives at least one, at commit. This module is the readable side of that rule:
it lists the items that break it, and the seed and the catalog import check it
before they commit, so a broken default is reported naming the item rather
than surfacing as a database error.

The rule: an active, live item with any live, active resolution has exactly
one live default, and that default is active. An item with no live, active
resolution has nothing to default to and is not checked.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

_QUERY = text("""
    SELECT i.id,
           count(r.id) FILTER (WHERE r.is_default) AS defaults,
           count(r.id) FILTER (WHERE r.is_default AND r.status <> 'active') AS inactive_defaults,
           string_agg(r.id, ', ' ORDER BY r.id) FILTER (WHERE r.status = 'active') AS live
    FROM catalog_items i
    JOIN item_resolutions r ON r.item_id = i.id AND r.deleted_at IS NULL
    WHERE i.deleted_at IS NULL AND i.status = 'active'
    GROUP BY i.id
    HAVING count(r.id) FILTER (WHERE r.status = 'active') > 0
       AND (count(r.id) FILTER (WHERE r.is_default) <> 1
            OR count(r.id) FILTER (WHERE r.is_default AND r.status <> 'active') > 0)
    ORDER BY i.id
""")


# The same rule one level down (migration f7c3d5e9a1b4): each live, active binding that has any live, active variant has exactly
# one live default variant, and it is active. A binding with no variant yet is not checked.
_BINDING_QUERY = text("""
    SELECT b.item_id, b.tech_stack_id,
           count(v.resolution_id) FILTER (WHERE v.is_default) AS defaults,
           count(v.resolution_id) FILTER (WHERE v.is_default AND v.status <> 'active') AS inactive_defaults,
           string_agg(v.resolution_id, ', ' ORDER BY v.resolution_id) FILTER (WHERE v.status = 'active') AS live
    FROM item_tech_stack_bindings b
    JOIN catalog_items i ON i.id = b.item_id AND i.deleted_at IS NULL AND i.status = 'active'
    JOIN resolution_tech_stack_variants v ON v.item_id = b.item_id AND v.tech_stack_id = b.tech_stack_id AND v.deleted_at IS NULL
    WHERE b.deleted_at IS NULL AND b.status = 'active'
    GROUP BY b.item_id, b.tech_stack_id
    HAVING count(v.resolution_id) FILTER (WHERE v.status = 'active') > 0
       AND (count(v.resolution_id) FILTER (WHERE v.is_default) <> 1
            OR count(v.resolution_id) FILTER (WHERE v.is_default AND v.status <> 'active') > 0)
    ORDER BY b.item_id, b.tech_stack_id
""")


def violations(db: Session) -> list[dict]:
    """Every active item without exactly one live, active default, and every binding without exactly one live, active
    default variant (those carry `tech_stack_id`)."""
    db.flush()
    found = [
        {"item_id": row.id, "defaults": row.defaults, "inactive_defaults": row.inactive_defaults, "live_resolutions": row.live}
        for row in db.execute(_QUERY)
    ]
    found += [
        {"item_id": row.item_id, "tech_stack_id": row.tech_stack_id, "defaults": row.defaults,
         "inactive_defaults": row.inactive_defaults, "live_resolutions": row.live}
        for row in db.execute(_BINDING_QUERY)
    ]
    return found


def describe(violation: dict) -> str:
    if violation.get("tech_stack_id"):
        return (f"{violation['item_id']} on {violation['tech_stack_id']}: {violation['defaults']} default variant(s), needs exactly "
                f"one, and it must be active (variants: {violation['live_resolutions']})")
    if violation["inactive_defaults"]:
        return f"{violation['item_id']}: its default is not active (live resolutions: {violation['live_resolutions']})"
    return (f"{violation['item_id']}: {violation['defaults']} defaults, needs exactly one "
            f"(live resolutions: {violation['live_resolutions']})")


def check(db: Session, where: str) -> None:
    """Raises ValueError naming every item without exactly one default."""
    found = violations(db)
    if found:
        raise ValueError(f"{where}: every active item needs exactly one default resolution:\n  "
                         + "\n  ".join(describe(v) for v in found))
