"""conversion option: each repository's one conversion option, chosen by a person, with who, where and when

- repositories.conversion_engine (added unused by f8b3d1a7c5e2) holds the option: 'github-copilot', 'claude-code', or an
  installation-specific extension's id (app.extensions). Its check is widened to any such id; no value is changed. A
  repository with none behaves as before: every conversion is prepared with every input set.
- repositories.conversion_engine_version: the choice's version for the edit's version check (app.auth.versions); 0
  when none was made. conversion_engine_by, _on and _at: who chose it, from which machine and when.

Only adds and widens: every existing row keeps its values (CLAUDE.md rule 15).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a3c5e7f9b2d4'
down_revision: Union[str, None] = 'e7a2c4d9b1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OPTION = "conversion_engine IS NULL OR conversion_engine ~ '^[a-z][a-z0-9-]{0,63}$'"
ENGINES = "conversion_engine IS NULL OR conversion_engine IN ('github-copilot', 'claude-code')"


def upgrade() -> None:
    op.drop_constraint('ck_repositories_conversion_engine', 'repositories', type_='check')
    op.create_check_constraint('ck_repositories_conversion_engine', 'repositories', OPTION)
    op.add_column('repositories', sa.Column('conversion_engine_version', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('repositories', sa.Column('conversion_engine_by', sa.Text(), nullable=True))
    op.add_column('repositories', sa.Column('conversion_engine_on', sa.Text(), nullable=True))
    op.add_column('repositories', sa.Column('conversion_engine_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('repositories', 'conversion_engine_at')
    op.drop_column('repositories', 'conversion_engine_on')
    op.drop_column('repositories', 'conversion_engine_by')
    op.drop_column('repositories', 'conversion_engine_version')
    op.drop_constraint('ck_repositories_conversion_engine', 'repositories', type_='check')
    op.create_check_constraint('ck_repositories_conversion_engine', 'repositories', ENGINES)
