"""hardcoded paths: the LLM's suggestion, beside the rules' answer

- hardcoded_paths gains llm_finding, llm_explanation, llm_action and llm_suggested_category: what GitHub Copilot
  suggests for a path (docs/38-PATH-CLASSIFICATION.md Part E). A suggestion only: category, actual usage and
  recommendation stay the rules' own.
- Rows whose category an earlier LLM step had changed (method llm) go back to the rules' answer: rescan the
  repository to refresh their recommendation.

Only adds columns.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f2b6d8a4c1e7'
down_revision: Union[str, None] = 'e5f1a3c7b9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = ('llm_finding', 'llm_explanation', 'llm_action', 'llm_suggested_category')


def upgrade() -> None:
    for column in COLUMNS:
        op.add_column('hardcoded_paths', sa.Column(column, sa.Text(), nullable=True))
    op.execute("UPDATE hardcoded_paths SET category = rule_category, reason = rule_reason, llm_at = NULL, "
               "method = CASE WHEN rule_category = 'REVIEW' THEN 'review' ELSE 'rule' END WHERE method = 'llm'")


def downgrade() -> None:
    for column in reversed(COLUMNS):
        op.drop_column('hardcoded_paths', column)
