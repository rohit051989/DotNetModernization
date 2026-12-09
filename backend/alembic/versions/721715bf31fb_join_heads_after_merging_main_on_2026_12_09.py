"""join two heads: main's ce4617d849b6 and this branch's 5cb25dbd99a1

Revision ID: 721715bf31fb
Revises: ce4617d849b6, 5cb25dbd99a1
Create Date: 2026-12-09

main's hardcoded path steps and the WAITING status ended in ce4617d849b6; this branch's
unused-code-and-vulnerability-analysis line had already been joined with main's earlier heads in 5cb25dbd99a1. Merging
main again left both as heads. Either may already be applied to a database, so neither is edited (rule 4); this
migration joins them, so `alembic upgrade head` has one head again. It changes nothing.
"""
from typing import Sequence, Union

revision: str = '721715bf31fb'
down_revision: Union[str, Sequence[str], None] = ('ce4617d849b6', '5cb25dbd99a1')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
