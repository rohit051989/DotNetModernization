"""entry_point_backend: the methods walked from the handler (flow)

Revision ID: f3b8d1a47c92
Revises: e7a2c9d4b1f6
Create Date: 2026-11-19 10:00:00.000000

- entry_point_backend.flow: the methods walked from the handler (at most 40), whether or not they reach an
  outbound call site, so the UI can draw A -> B -> C for an operation that calls no database, SOAP or REST
  service (outbound-invocation-inventory 1.6.0).
- entry_point_backend.flow_truncated: more methods were walked than flow holds.
Existing rows get an empty flow until the repository is rescanned; nothing is dropped or rewritten.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f3b8d1a47c92'
down_revision: Union[str, None] = 'e7a2c9d4b1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('entry_point_backend', sa.Column('flow', postgresql.JSONB(astext_type=sa.Text()),
                                                   server_default=sa.text("'[]'::jsonb"), nullable=False))
    op.add_column('entry_point_backend', sa.Column('flow_truncated', sa.Boolean(),
                                                   server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    op.drop_column('entry_point_backend', 'flow_truncated')
    op.drop_column('entry_point_backend', 'flow')
