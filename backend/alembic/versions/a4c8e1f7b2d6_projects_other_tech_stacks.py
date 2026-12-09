"""projects may be of another tech stack (npm): widen two value lists, as docs/DATA-MODEL-MULTI-TECH-STACK.html says

- ck_projects_language: adds 'javascript' and 'typescript'.
- ck_projects_package_management_style: adds 'npm'.

The structural type has no check, so it needs no change; project_format is not widened (an npm project's is 'unknown').
No new table and no new column.

Each check is dropped and recreated with the old values plus the new ones (the pattern of a6d4e8f21c93 and
d4e9b6a17f58), so every existing row still satisfies it and nothing is rewritten. No data changes.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'a4c8e1f7b2d6'
down_revision: Union[str, None] = 'f3b9d2e6a8c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD = {
    'ck_projects_language': ("language", ("csharp", "vb", "fsharp", "sql", "ssis", "cpp", "shared", "unknown")),
    'ck_projects_package_management_style': ("package_management_style",
                                             ("packagereference", "packages_config", "mixed", "none")),
}
ADDED = {
    'ck_projects_language': ("javascript", "typescript"),
    'ck_projects_package_management_style': ("npm",),
}


def _in_list(column: str, values: tuple) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    for name, (column, values) in OLD.items():
        op.drop_constraint(name, 'projects', type_='check')
        op.create_check_constraint(name, 'projects', _in_list(column, values + ADDED[name]))


def downgrade() -> None:
    # Only possible while no row uses a new value; the downgrade fails loudly otherwise rather than delete data.
    for name, (column, values) in OLD.items():
        op.drop_constraint(name, 'projects', type_='check')
        op.create_check_constraint(name, 'projects', _in_list(column, values))
