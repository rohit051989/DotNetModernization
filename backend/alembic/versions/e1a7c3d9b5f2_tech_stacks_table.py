"""tech_stacks: the reference table of tech stacks

- tech_stacks (id, display_name, project_languages, package_manager, status, sort_order), with the rows `dotnet`
  (active) and `npm` (planned). Inserting a reference row tags nothing: no existing project, package or item changes.
  Which stacks are on is the ENABLED_TECH_STACKS setting, not this table (docs/DATA-MODEL-MULTI-TECH-STACK.html).

Only adds.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'e1a7c3d9b5f2'
down_revision: Union[str, None] = 'f8b4d6a1c3e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'tech_stacks',
        sa.Column('id', sa.Text(), primary_key=True),
        sa.Column('display_name', sa.Text(), nullable=False),
        sa.Column('project_languages', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('package_manager', sa.Text(), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='planned'),
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
        sa.CheckConstraint("status IN ('active', 'planned')", name='ck_tech_stacks_status'),
        sa.CheckConstraint("id ~ '^[a-z][a-z0-9_]{0,31}$'", name='ck_tech_stacks_id'),
    )
    op.execute(
        "INSERT INTO tech_stacks (id, display_name, project_languages, package_manager, status, sort_order) VALUES "
        "('dotnet', '.NET', '[\"csharp\", \"vb\", \"fsharp\"]'::jsonb, 'nuget', 'active', 0), "
        "('npm', 'React and Node', '[\"typescript\", \"javascript\"]'::jsonb, 'npm', 'planned', 10)")


def downgrade() -> None:
    op.drop_table('tech_stacks')
