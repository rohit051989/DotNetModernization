"""join two lines of migrations again: this branch's and main's resolution phases and engagement guidance

main added decision outcome, resolution confirm-design, resolution phase and engagement guidance (c6e1a9d4f2b8 to
f8b4d6a1c3e5) after b5d2e8f4a1c7, which d9e1b6f2a5c8 had already joined with the unused-code-and-vulnerability-analysis
rename. This joins the two heads so `alembic upgrade head` has one head again. It changes nothing in the database.
"""
from typing import Sequence, Union

revision: str = 'e2c7a4f9b1d6'
down_revision: Union[str, Sequence[str], None] = ('d9e1b6f2a5c8', 'f8b4d6a1c3e5')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
