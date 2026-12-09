"""hardcoded paths: the LLM decides the category

- The category of a hardcoded path is now the LLM's (docs/38-PATH-CLASSIFICATION.md Part F): until the LLM step has
  run, a path is PENDING ("Not categorised yet") with method `pending`, status REVIEW and the recommendation to run
  it. The rules' category stays in rule_category, for comparison only.
- llm_suggested_category goes: the LLM's category is the category itself.

Existing rows become PENDING; their LLM finding, explanation and recommended action stay.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a8c3e5f7b9d1'
down_revision: Union[str, None] = 'f2b6d8a4c1e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PENDING_RECOMMENDATION = ("Run the LLM categorisation for this repository (python -m app.paths.llm export, then "
                          "import) to decide the category.")


def upgrade() -> None:
    op.drop_constraint('ck_hardcoded_paths_method', 'hardcoded_paths', type_='check')
    op.create_check_constraint('ck_hardcoded_paths_method', 'hardcoded_paths',
                               "method IN ('rule', 'llm', 'review', 'pending')")
    op.drop_column('hardcoded_paths', 'llm_suggested_category')
    op.execute(sa.text("UPDATE hardcoded_paths SET category = 'PENDING', method = 'pending', reason = '', "
                       "status = 'REVIEW', recommendation = :r WHERE method <> 'llm'").bindparams(r=PENDING_RECOMMENDATION))


def downgrade() -> None:
    op.execute("UPDATE hardcoded_paths SET category = rule_category, reason = rule_reason, "
               "method = CASE WHEN rule_category = 'REVIEW' THEN 'review' ELSE 'rule' END WHERE method IN ('pending', 'llm')")
    op.add_column('hardcoded_paths', sa.Column('llm_suggested_category', sa.Text(), nullable=True))
    op.drop_constraint('ck_hardcoded_paths_method', 'hardcoded_paths', type_='check')
    op.create_check_constraint('ck_hardcoded_paths_method', 'hardcoded_paths', "method IN ('rule', 'llm', 'review')")
