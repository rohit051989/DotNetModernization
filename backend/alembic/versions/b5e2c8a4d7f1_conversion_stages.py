"""conversion stages: review, external preparation and conversion

Revision ID: b5e2c8a4d7f1
Revises: f8b4d6a1c3e5
Create Date: 2026-11-27

One new table, nothing existing changed (rule 15): `conversion_stages`, one row per stage of one conversion of a
repository (app.engine.stages), with its status (waiting, in progress, completed, refused, skipped), the reason, the
evidence it was read from, what it produced, and a version for the skip's version check. Engagement data: deleted with
its repository. A conversion prepared before this migration has no rows; its stages are made, waiting, the first time
its Conversion tab is read on its machine.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'b5e2c8a4d7f1'
down_revision: Union[str, None] = 'f8b4d6a1c3e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'conversion_stages',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('conversion_number', sa.Integer(), nullable=False),
        sa.Column('stage', sa.Text(), nullable=False),
        sa.Column('status', sa.Text(), nullable=False, server_default='waiting'),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('details', postgresql.JSONB(), nullable=True),
        sa.Column('prepared_at', sa.Text(), nullable=True),
        sa.Column('evidence', postgresql.JSONB(), nullable=True),
        sa.Column('result', postgresql.JSONB(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('updated_by', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('repository_id', 'conversion_number', 'stage', name='uq_conversion_stages_stage'),
        sa.CheckConstraint("stage IN ('review', 'external', 'conversion')", name='ck_conversion_stages_stage'),
        sa.CheckConstraint("status IN ('waiting', 'in_progress', 'completed', 'refused', 'skipped')",
                           name='ck_conversion_stages_status'),
    )
    op.create_index('ix_conversion_stages_repository_id', 'conversion_stages', ['repository_id'])


def downgrade() -> None:
    op.drop_index('ix_conversion_stages_repository_id', table_name='conversion_stages')
    op.drop_table('conversion_stages')
