"""resolution report only

Revision ID: e7a2c4d9b1f6
Revises: c3e8a5f2d9b4
Create Date: 2026-12-15

36-COPILOT-ENHANCED-CONVERSION "Report-only resolutions": a catalog resolution that asks for a report and changes no
code. Its work item's places are for reference, and its task asks for a report of them. False for every existing row;
the seed sets it on the factory resolutions seed/data/report_only.yaml lists, through app/items/baseline.py, never on a
row edited since it was seeded.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e7a2c4d9b1f6'
down_revision: Union[str, None] = 'c3e8a5f2d9b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('item_resolutions', sa.Column('report_only', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('item_resolutions', 'report_only')
