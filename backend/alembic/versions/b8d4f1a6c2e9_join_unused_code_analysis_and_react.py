"""join main's unused-code analysis migrations with the React / tech stack line

Joins two heads and changes nothing: no table, column or index.
"""
from typing import Sequence, Union

revision: str = 'b8d4f1a6c2e9'
down_revision: Union[str, Sequence[str], None] = ('721715bf31fb', 'a3b9c5d1e7f2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
