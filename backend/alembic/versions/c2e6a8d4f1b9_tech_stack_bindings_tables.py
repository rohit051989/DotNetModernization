"""per tech stack bindings, variants and signal support: three empty tables

docs/DATA-MODEL-MULTI-TECH-STACK.html, "New tables", exactly as listed there and nothing more:

- item_tech_stack_bindings (PK item_id + tech_stack_id): the detection, excluded roles and engine guidance an item
  has on one tech stack, with its readiness and soft-delete columns.
- resolution_tech_stack_variants (PK resolution_id + tech_stack_id): one tech stack's form of a resolution, with a
  partial unique index allowing one live default per item and tech stack.
- signal_tech_stack_support (PK signal_name + tech_stack_id): whether a tech stack's scan can see a signal.

The tables are created empty. No existing table, row or column changes: an item with no binding keeps the detection it
has on `catalog_items`, so every existing item behaves as before. Only adds.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'c2e6a8d4f1b9'
down_revision: Union[str, None] = 'b7d3f5a9c1e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'item_tech_stack_bindings',
        sa.Column('item_id', sa.Text(), sa.ForeignKey('catalog_items.id'), nullable=False),
        sa.Column('tech_stack_id', sa.Text(), sa.ForeignKey('tech_stacks.id'), nullable=False),
        sa.Column('detection', postgresql.JSONB(), nullable=False),
        sa.Column('excluded_roles', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('engine_guidance', sa.Text(), nullable=True),
        sa.Column('state', sa.Text(), nullable=False, server_default='not_ready'),
        sa.Column('state_reason', postgresql.JSONB(), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted_by', sa.Text(), nullable=True),
        sa.Column('seeded_hash', sa.Text(), nullable=True),
        sa.Column('edit_version', sa.Integer(), nullable=False, server_default='1'),
        sa.PrimaryKeyConstraint('item_id', 'tech_stack_id', name='pk_item_tech_stack_bindings'),
        sa.CheckConstraint("state IN ('ready', 'not_ready')", name='ck_item_tech_stack_bindings_state'),
        sa.CheckConstraint("status IN ('active', 'deprecated')", name='ck_item_tech_stack_bindings_status'),
    )

    op.create_table(
        'resolution_tech_stack_variants',
        sa.Column('resolution_id', sa.Text(), sa.ForeignKey('item_resolutions.id'), nullable=False),
        sa.Column('tech_stack_id', sa.Text(), sa.ForeignKey('tech_stacks.id'), nullable=False),
        sa.Column('item_id', sa.Text(), sa.ForeignKey('catalog_items.id'), nullable=False),
        sa.Column('is_default', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('target_description', sa.Text(), nullable=True),
        sa.Column('engine_guidance', sa.Text(), nullable=True),
        sa.Column('impact_rules', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('effort', sa.Text(), nullable=True),
        sa.Column('consumer_impact', sa.Text(), nullable=True),
        sa.Column('linux_compatible', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('container_ready', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted_by', sa.Text(), nullable=True),
        sa.Column('seeded_hash', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('resolution_id', 'tech_stack_id', name='pk_resolution_tech_stack_variants'),
        sa.CheckConstraint("effort IS NULL OR effort IN ('low', 'medium', 'high')",
                           name='ck_resolution_tech_stack_variants_effort'),
        sa.CheckConstraint("consumer_impact IS NULL OR consumer_impact IN ('none', 'low', 'medium', 'high')",
                           name='ck_resolution_tech_stack_variants_consumer_impact'),
        sa.CheckConstraint("status IN ('active', 'deprecated')", name='ck_resolution_tech_stack_variants_status'),
    )
    op.create_index('uq_resolution_variants_one_default', 'resolution_tech_stack_variants',
                    ['item_id', 'tech_stack_id'], unique=True,
                    postgresql_where=sa.text('is_default AND deleted_at IS NULL'))

    op.create_table(
        'signal_tech_stack_support',
        sa.Column('signal_name', sa.Text(), sa.ForeignKey('signal_registry_entries.name'), nullable=False),
        sa.Column('tech_stack_id', sa.Text(), sa.ForeignKey('tech_stacks.id'), nullable=False),
        sa.Column('extractor_name', sa.Text(), sa.ForeignKey('extractors.name'), nullable=False),
        sa.Column('state', sa.Text(), nullable=False, server_default='not_ready'),
        sa.Column('state_reason', postgresql.JSONB(), nullable=True),
        sa.Column('introduced_in_version', sa.Text(), nullable=False),
        sa.Column('seeded_hash', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('signal_name', 'tech_stack_id', name='pk_signal_tech_stack_support'),
        sa.CheckConstraint("state IN ('ready', 'not_ready')", name='ck_signal_tech_stack_support_state'),
    )


def downgrade() -> None:
    op.drop_table('signal_tech_stack_support')
    op.drop_index('uq_resolution_variants_one_default', table_name='resolution_tech_stack_variants')
    op.drop_table('resolution_tech_stack_variants')
    op.drop_table('item_tech_stack_bindings')
