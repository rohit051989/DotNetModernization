"""join two heads: the two merges of entry_point_backend flow and conversion stages

Revision ID: 7eab0539f53c
Revises: 4f67a3335d44, c4d9e2f7a1b6
Create Date: 2026-12-03

4f67a3335d44 and c4d9e2f7a1b6 both join b5e2c8a4d7f1 and f3b8d1a47c92, so `alembic upgrade head` saw two heads. Either
may already be applied to a database, so neither is edited (rule 4); this migration joins them. It changes nothing.
"""
from typing import Sequence, Union

revision: str = '7eab0539f53c'
down_revision: Union[str, Sequence[str], None] = ('4f67a3335d44', 'c4d9e2f7a1b6')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
