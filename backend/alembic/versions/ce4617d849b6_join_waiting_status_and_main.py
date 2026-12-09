"""join two heads: the waiting status merge and main's join of the conversion stages

Revision ID: ce4617d849b6
Revises: 7eab0539f53c, d6f1a3c8e2b4
Create Date: 2026-12-09

7eab0539f53c (main) and d6f1a3c8e2b4 (the hardcoded path steps' WAITING status) both descend from c4d9e2f7a1b6, so
`alembic upgrade head` saw two heads. Either may already be applied to a database, so neither is edited (rule 4); this
migration joins them. It changes nothing.
"""
from typing import Sequence, Union

revision: str = 'ce4617d849b6'
down_revision: Union[str, Sequence[str], None] = ('7eab0539f53c', 'd6f1a3c8e2b4')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
