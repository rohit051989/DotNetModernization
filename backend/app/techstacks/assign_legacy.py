"""The one-time assignment of legacy rows to .NET.

Before other tech stacks, the platform knew only .NET, so a row written then has no tech stack (`tech_stack_id` NULL).
Readers treat NULL as .NET (`app.techstacks.filters`), and a rescan stamps the stack. This sets NULL to 'dotnet' on
the tables that carry the column for a repository's data, so a database with only .NET switched on shows only .NET.

Only NULL rows change: a row that already has a stack (a React project) is never touched. Safe to run again.

    python -m app.techstacks.assign_legacy
"""
from sqlalchemy import text

from app.db import SessionLocal

TABLES = ("projects", "project_packages", "package_assessments")


def assign() -> dict[str, int]:
    """Set NULL to 'dotnet'; returns the rows changed per table. Does nothing when 'dotnet' is not a known stack."""
    changed: dict[str, int] = {}
    with SessionLocal() as db:
        if db.execute(text("SELECT 1 FROM tech_stacks WHERE id = 'dotnet'")).first() is None:
            return changed
        for table in TABLES:
            result = db.execute(text(f"UPDATE {table} SET tech_stack_id = 'dotnet' WHERE tech_stack_id IS NULL"))
            changed[table] = result.rowcount
        db.commit()
    return changed


def main() -> None:
    changed = assign()
    if not changed:
        print("Legacy rows: skipped, the 'dotnet' tech stack is not seeded.")
        return
    print("Legacy rows assigned to .NET: " + ", ".join(f"{t} {n}" for t, n in changed.items()))


if __name__ == "__main__":
    main()
