"""engagement_path_decisions: an engagement's decision per category of hardcoded path

One catalog item (hardcoded-windows-path) plus one category is one decision (docs/38-PATH-CLASSIFICATION.md Part I):
a row here is the engagement's choice for that category; there is no default. New resolutions of the item come with the catalog (seed and catalog/items).

Only adds a table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b9d4f6a8c2e3'
down_revision: Union[str, None] = 'a8c3e5f7b9d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'engagement_path_decisions',
        sa.Column('engagement_id', sa.Text(), sa.ForeignKey('engagements.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('category', sa.Text(), primary_key=True),
        sa.Column('resolution_id', sa.Text(), sa.ForeignKey('item_resolutions.id'), nullable=False),
        sa.Column('rationale', sa.Text(), nullable=True),
        sa.Column('decided_by', sa.Text(), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS engagement_path_decisions")
