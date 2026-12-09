"""merge main's migrations with the execution status WAITING

Revision ID: d6f1a3c8e2b4
Revises: c4d9e2f7a1b6, b7e4c2a9d1f6
Create Date: 2026-12-04

Joins the two branches of the migration history after merging main into the hardcoded path work: main's (conversion
stages and the entry points' backend flow, joined at c4d9e2f7a1b6) and the LLM category mapping step's (execution and
step status WAITING, b7e4c2a9d1f6). No schema change of its own: neither branch touches the other's tables or
constraints.
"""
from typing import Sequence, Union

revision: str = 'd6f1a3c8e2b4'
down_revision: Union[str, Sequence[str], None] = ('c4d9e2f7a1b6', 'b7e4c2a9d1f6')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
