"""join two heads: main's 7eab0539f53c and this branch's 5581b73248ce

Revision ID: 5cb25dbd99a1
Revises: 7eab0539f53c, 5581b73248ce
Create Date: 2026-12-08

main joined its two merges of entry_point_backend flow and conversion stages in 7eab0539f53c (2026-12-03); this branch
had already joined c4d9e2f7a1b6 with its unused-code-and-vulnerability-analysis line in 5581b73248ce. Merging main
again left both as heads. Either may already be applied to a database, so neither is edited (rule 4); this migration
joins them, so `alembic upgrade head` has one head again. It changes nothing.
"""
from typing import Sequence, Union

revision: str = '5cb25dbd99a1'
down_revision: Union[str, Sequence[str], None] = ('7eab0539f53c', '5581b73248ce')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
