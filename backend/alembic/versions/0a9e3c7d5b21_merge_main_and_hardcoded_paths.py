"""merge main's migrations with the hardcoded path migrations

Revision ID: 0a9e3c7d5b21
Revises: f8b4d6a1c3e5, f4b8d2a6c3e7
Create Date: 2026-11-30

Joins the two branches of the migration history after merging main into the hardcoded path work: main's
(engagement feeds and guidance, decision outcome, resolution phase and design questions, conversion engine, ending
at f8b4d6a1c3e5) and the hardcoded path classification's (hardcoded_paths, catalog item categories, decisions per
category, ending at f4b8d2a6c3e7). No schema change of its own: neither branch touches the other's tables or columns.
"""
from typing import Sequence, Union

revision: str = '0a9e3c7d5b21'
down_revision: Union[str, Sequence[str], None] = ('f8b4d6a1c3e5', 'f4b8d2a6c3e7')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
