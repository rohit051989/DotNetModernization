"""engagement decisions per tech stack: a nullable tech_stack_id and the unique index that goes with it

docs/DATA-MODEL-MULTI-TECH-STACK.html, existing tables:

- engagement_decisions.tech_stack_id (nullable, refers to tech_stacks.id): NULL means the decision covers every tech stack
  the item is bound to, which is how every existing decision keeps working.
- uq_engagement_decisions_live is replaced by a unique index on (engagement_id, item_id, tech_stack_id) with NULLS NOT
  DISTINCT, where the decision is not superseded. Every existing row has a NULL tech stack, so two live decisions of one item
  in one engagement are refused exactly as before.

Adds a column and swaps one index for a wider one; no row is rewritten.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e6a2b4d8c0f1'
down_revision: Union[str, None] = 'd5f1a3c7b9e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('engagement_decisions', sa.Column('tech_stack_id', sa.Text(), nullable=True))
    op.create_foreign_key('fk_engagement_decisions_tech_stack', 'engagement_decisions', 'tech_stacks',
                          ['tech_stack_id'], ['id'])
    op.drop_index('uq_engagement_decisions_live', table_name='engagement_decisions')
    op.execute("CREATE UNIQUE INDEX uq_engagement_decisions_live ON engagement_decisions "
               "(engagement_id, item_id, tech_stack_id) NULLS NOT DISTINCT WHERE status <> 'superseded'")


def downgrade() -> None:
    # Fails loudly while an engagement holds a decision for a single tech stack beside another, rather than delete data.
    op.drop_index('uq_engagement_decisions_live', table_name='engagement_decisions')
    op.create_index('uq_engagement_decisions_live', 'engagement_decisions', ['engagement_id', 'item_id'], unique=True,
                    postgresql_where=sa.text("status <> 'superseded'"))
    op.drop_constraint('fk_engagement_decisions_tech_stack', 'engagement_decisions', type_='foreignkey')
    op.drop_column('engagement_decisions', 'tech_stack_id')
