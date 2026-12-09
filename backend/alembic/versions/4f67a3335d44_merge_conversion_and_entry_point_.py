"""merge conversion and entry point revisions

Revision ID: 4f67a3335d44
Revises: b5e2c8a4d7f1, f3b8d1a47c92
Create Date: 2026-12-01 14:47:58.112175

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4f67a3335d44'
down_revision: Union[str, None] = ('b5e2c8a4d7f1', 'f3b8d1a47c92')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
