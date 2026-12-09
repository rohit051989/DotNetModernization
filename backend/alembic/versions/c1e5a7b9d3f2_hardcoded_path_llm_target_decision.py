"""hardcoded paths: the LLM's recommended target decision

- hardcoded_paths gains llm_target_decision (a resolution of the decision item, hardcoded-windows-path) and
  llm_target_decision_reason: the target decision the LLM recommends for the path, and why
  (docs/38-PATH-CLASSIFICATION.md Part F). A recommendation only: the engagement's decision per category is chosen by
  a person (engagement_path_decisions).

Only adds columns.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c1e5a7b9d3f2'
down_revision: Union[str, None] = 'b9d4f6a8c2e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('hardcoded_paths', sa.Column('llm_target_decision', sa.Text(), nullable=True))
    op.add_column('hardcoded_paths', sa.Column('llm_target_decision_reason', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('hardcoded_paths', 'llm_target_decision_reason')
    op.drop_column('hardcoded_paths', 'llm_target_decision')
