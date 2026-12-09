"""join two heads: the React / npm work and master's conversion stages

Revision ID: d6a1f8c3e5b7
Revises: c4d9e2f7a1b6, f7c3d5e9a1b4
Create Date: 2026-12-04

The React / npm branch went on from the tech-stack migrations to f7c3d5e9a1b4 while master went on to c4d9e2f7a1b6.
Both have been applied to databases, so neither is edited (rule 4); this migration joins them, so `alembic upgrade head`
has one head again. It changes nothing: a database that ran only one side runs the other side's migrations, then this one.
"""
from typing import Sequence, Union

revision: str = 'd6a1f8c3e5b7'
down_revision: Union[str, Sequence[str], None] = ('c4d9e2f7a1b6', 'f7c3d5e9a1b4')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
