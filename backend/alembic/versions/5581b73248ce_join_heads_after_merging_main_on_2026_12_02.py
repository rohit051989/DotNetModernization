"""join two heads again: main's conversion stages and this branch's unused-code-and-vulnerability-analysis line

Revision ID: 5581b73248ce
Revises: c4d9e2f7a1b6, e2c7a4f9b1d6
Create Date: 2026-12-02

main added conversion stages and the entry_point_backend flow, joined in c4d9e2f7a1b6, after the revision that
e2c7a4f9b1d6 had already joined with this branch's unused-code-and-vulnerability-analysis migrations. Merging main
again left two heads; this joins them so `alembic upgrade head` has one head again. Neither line is edited
(rule 4). It changes nothing in the database.
"""
from typing import Sequence, Union

revision: str = '5581b73248ce'
down_revision: Union[str, Sequence[str], None] = ('c4d9e2f7a1b6', 'e2c7a4f9b1d6')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
