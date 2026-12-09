"""join the React / tech stack line with main's hardcoded-path line, and give one decision index both

Two lines of migrations each replaced `uq_engagement_decisions_live` with its own columns: the tech stack line with
(engagement_id, item_id, tech_stack_id), the hardcoded-path line with (engagement_id, item_id, category, path_file,
path_value). Whichever ran last would leave a database with only its own columns. This revision joins the two heads and
sets the index to all of them, whichever order they ran in. No row is changed, and an index with more columns refuses
nothing the narrower ones allowed.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'a3b9c5d1e7f2'
down_revision: Union[str, Sequence[str], None] = ('d6a1f8c3e5b7', 'ce4617d849b6')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_engagement_decisions_live")
    op.execute("CREATE UNIQUE INDEX uq_engagement_decisions_live ON engagement_decisions "
               "(engagement_id, item_id, tech_stack_id, category, path_file, path_value) NULLS NOT DISTINCT "
               "WHERE status <> 'superseded'")


def downgrade() -> None:
    # The two lines' own downgrades each rebuild the index they need; leave the wider one in place.
    pass
