"""join two heads: entry_point_backend flow and conversion stages

Revision ID: c4d9e2f7a1b6
Revises: b5e2c8a4d7f1, f3b8d1a47c92
Create Date: 2026-12-01

f3b8d1a47c92 (entry_point_backend.flow) was written on a client's installation on top of e7a2c9d4b1f6, while our own
migrations went on from the same revision to b5e2c8a4d7f1. Both have been applied to databases, so neither is edited
(rule 4); this migration joins them, so `alembic upgrade head` has one head again. It changes nothing.

- A database at b5e2c8a4d7f1 (master before the import) runs f3b8d1a47c92, which only adds two columns with defaults,
  then this one.
- A database that already ran f3b8d1a47c92 beside our migrations runs only this one.
"""
from typing import Sequence, Union

revision: str = 'c4d9e2f7a1b6'
down_revision: Union[str, Sequence[str], None] = ('b5e2c8a4d7f1', 'f3b8d1a47c92')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
