"""package assessments may come from the npm registry: widen one value list

- ck_package_assessments_feed_source: adds 'npm_registry' (docs/DATA-MODEL-MULTI-TECH-STACK.html, existing tables:
  "Widen declaration_source ... and feed_source (npm registry)"). declaration_source already allows 'package_json' and
  'lockfile' (b7d3f5a9c1e8).

Dropped and recreated with the old values plus the new one, so every existing row still satisfies it and nothing is
rewritten. No new table and no new column.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'd5f1a3c7b9e2'
down_revision: Union[str, None] = 'c2e6a8d4f1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NAME = 'ck_package_assessments_feed_source'
OLD = "feed_source IS NULL OR feed_source IN ('client_feed', 'nuget_org_fallback')"
NEW = "feed_source IS NULL OR feed_source IN ('client_feed', 'nuget_org_fallback', 'npm_registry')"


def upgrade() -> None:
    op.drop_constraint(NAME, 'package_assessments', type_='check')
    op.create_check_constraint(NAME, 'package_assessments', NEW)


def downgrade() -> None:
    # Fails loudly while a row uses the new value, rather than delete data.
    op.drop_constraint(NAME, 'package_assessments', type_='check')
    op.create_check_constraint(NAME, 'package_assessments', OLD)
