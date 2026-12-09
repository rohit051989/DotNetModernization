"""project_packages may be declared in a package.json or a lock file (npm): widen one value list

- ck_project_packages_declaration_source: adds 'package_json' and 'lockfile'
  (docs/DATA-MODEL-MULTI-TECH-STACK.html, existing tables).

Dropped and recreated with the old values plus the new ones, so every existing row still satisfies it and nothing is
rewritten. No new table and no new column.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'b7d3f5a9c1e8'
down_revision: Union[str, None] = 'a4c8e1f7b2d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NAME = 'ck_project_packages_declaration_source'
OLD = ("packagereference", "packages_config")
NEW = OLD + ("package_json", "lockfile")


def _in_list(values: tuple) -> str:
    return f"declaration_source IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.drop_constraint(NAME, 'project_packages', type_='check')
    op.create_check_constraint(NAME, 'project_packages', _in_list(NEW))


def downgrade() -> None:
    # Fails loudly while a row uses a new value, rather than delete data.
    op.drop_constraint(NAME, 'project_packages', type_='check')
    op.create_check_constraint(NAME, 'project_packages', _in_list(OLD))
