"""join two lines of migrations: the unused-code-and-vulnerability-analysis rename and main's conversion engine

The rename (f3b7c2e59a41, a7d2e8c41b93) and main's conversion engine, feed version and package lookup rule
(f8b3d1a7c5e2, a1c4e7b2d9f3, b5d2e8f4a1c7) both follow e7a2c9d4b1f6, on branches merged together. This joins the two
heads so `alembic upgrade head` has one head again. It changes nothing in the database.
"""
from typing import Sequence, Union

revision: str = 'd9e1b6f2a5c8'
down_revision: Union[str, Sequence[str], None] = ('a7d2e8c41b93', 'b5d2e8f4a1c7')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
