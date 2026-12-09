"""hardcoded paths: every hardcoded path a repository holds, with its path type and category

- hardcoded_paths: one row per path per place it is written (app.paths; docs/38-PATH-CLASSIFICATION.md), written by
  path-classification: file, line, value, path type (how it is written), category (what it is used for) and how the
  category was decided (rule, llm, review).
- hardcoded_path_scans: when each repository was last scanned for them.

Only adds tables.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'd7a2c4e9f1b3'
down_revision: Union[str, None] = 'c3e9a7b5d1f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'hardcoded_paths',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True),
                  sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('projects.id', ondelete='SET NULL')),
        sa.Column('file_path', sa.Text(), nullable=False),
        sa.Column('line', sa.Integer()),
        sa.Column('original_value', sa.Text(), nullable=False),
        sa.Column('path_type', sa.Text(), nullable=False),
        sa.Column('resolution', sa.Text(), nullable=False),
        sa.Column('config_key', sa.Text()),
        sa.Column('code_name', sa.Text()),
        sa.Column('access', sa.Text(), nullable=False),
        sa.Column('uses', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('category', sa.Text(), nullable=False),
        sa.Column('method', sa.Text(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('rule_category', sa.Text(), nullable=False),
        sa.Column('rule_reason', sa.Text(), nullable=False),
        sa.Column('llm_at', sa.DateTime(timezone=True)),
        sa.Column('step_execution_id', postgresql.UUID(as_uuid=True)),
        sa.Column('classified_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("method IN ('rule', 'llm', 'review')", name='ck_hardcoded_paths_method'),
    )
    op.create_index('uq_hardcoded_paths_place', 'hardcoded_paths',
                    ['repository_id', 'file_path', 'line', 'original_value', 'path_type'], unique=True,
                    postgresql_nulls_not_distinct=True)
    op.create_index('ix_hardcoded_paths_repository', 'hardcoded_paths', ['repository_id', 'category'])
    op.create_table(
        'hardcoded_path_scans',
        sa.Column('repository_id', postgresql.UUID(as_uuid=True),
                  sa.ForeignKey('repositories.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('scanned_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('paths_found', sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS hardcoded_path_scans')
    op.execute('DROP TABLE IF EXISTS hardcoded_paths')
    op.execute('DROP TABLE IF EXISTS path_classifications')   # this revision's first draft, never released
