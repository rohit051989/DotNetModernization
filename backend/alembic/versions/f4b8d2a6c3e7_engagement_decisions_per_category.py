"""engagement_decisions per category and per path: one item plus one category is one decision

- engagement_decisions gains category, path_file and path_value (docs/38-PATH-CLASSIFICATION.md Part I): the
  decision for one category of an item (catalog_items.categories), or for one path (an exception to its category's
  decision), through the usual decision flow (rationale, approver, status, history). Null for an item's own
  decision, which is unchanged.
- The live-decision rule becomes one engagement + item + category + path (nulls equal): an item's own decision is
  still one per engagement.
- The decisions per category made so far (engagement_path_decisions) move here as pending decisions, and that table
  goes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f4b8d2a6c3e7'
down_revision: Union[str, None] = 'e3a7c9b1d5f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for column in ('category', 'path_file', 'path_value'):
        op.add_column('engagement_decisions', sa.Column(column, sa.Text(), nullable=True))
    op.create_check_constraint('ck_engagement_decisions_path', 'engagement_decisions',
                               "(path_file IS NULL) = (path_value IS NULL)")
    op.drop_index('uq_engagement_decisions_live', table_name='engagement_decisions')
    op.execute("CREATE UNIQUE INDEX uq_engagement_decisions_live ON engagement_decisions "
               "(engagement_id, item_id, category, path_file, path_value) NULLS NOT DISTINCT "
               "WHERE status <> 'superseded'")
    op.execute("""
        INSERT INTO engagement_decisions (id, engagement_id, item_id, resolution_id, rationale, evaluation_notes, status,
                                          source, category, created_at, updated_at, version)
        SELECT gen_random_uuid(), d.engagement_id, 'hardcoded-windows-path', d.resolution_id, d.rationale,
               'Chosen per category before decisions per category followed the usual flow'
               || COALESCE(' (by ' || d.decided_by || ')', ''),
               'pending', 'manual', d.category, d.decided_at, d.decided_at, 1
        FROM engagement_path_decisions d
        WHERE EXISTS (SELECT 1 FROM catalog_items i WHERE i.id = 'hardcoded-windows-path')""")
    op.execute("DROP TABLE IF EXISTS engagement_path_decisions")


def downgrade() -> None:
    op.create_table(
        'engagement_path_decisions',
        sa.Column('engagement_id', sa.Text(), sa.ForeignKey('engagements.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('category', sa.Text(), primary_key=True),
        sa.Column('resolution_id', sa.Text(), sa.ForeignKey('item_resolutions.id'), nullable=False),
        sa.Column('rationale', sa.Text(), nullable=True),
        sa.Column('decided_by', sa.Text(), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    )
    op.execute("""
        INSERT INTO engagement_path_decisions (engagement_id, category, resolution_id, rationale, decided_at)
        SELECT engagement_id, category, resolution_id, rationale, updated_at FROM engagement_decisions
        WHERE category IS NOT NULL AND path_file IS NULL AND status <> 'superseded' AND resolution_id IS NOT NULL""")
    op.execute("DELETE FROM engagement_decisions WHERE category IS NOT NULL OR path_file IS NOT NULL")
    op.drop_index('uq_engagement_decisions_live', table_name='engagement_decisions')
    op.create_index('uq_engagement_decisions_live', 'engagement_decisions', ['engagement_id', 'item_id'], unique=True,
                    postgresql_where=sa.text("status <> 'superseded'"))
    op.drop_constraint('ck_engagement_decisions_path', 'engagement_decisions', type_='check')
    for column in ('path_value', 'path_file', 'category'):
        op.drop_column('engagement_decisions', column)
