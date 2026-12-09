"""hardcoded paths: actual usage, PASS / FAIL / REVIEW status, recommendation, and which scanner found each path

- hardcoded_paths gains detected_by (scanner: the existing fingerprint scanner; pattern: the additional patterns),
  actual_usage, status (PASS, FAIL, REVIEW) and recommendation (docs/38-PATH-CLASSIFICATION.md Part E). Existing rows
  get REVIEW and empty text until the repository is rescanned, which rewrites them.

Only adds columns.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5f1a3c7b9d2'
down_revision: Union[str, None] = 'd7a2c4e9f1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('hardcoded_paths', sa.Column('detected_by', sa.Text(), nullable=False, server_default='pattern'))
    op.add_column('hardcoded_paths', sa.Column('actual_usage', sa.Text(), nullable=False, server_default=''))
    op.add_column('hardcoded_paths', sa.Column('status', sa.Text(), nullable=False, server_default='REVIEW'))
    op.add_column('hardcoded_paths', sa.Column('recommendation', sa.Text(), nullable=False, server_default=''))
    op.create_check_constraint('ck_hardcoded_paths_status', 'hardcoded_paths', "status IN ('PASS', 'FAIL', 'REVIEW')")


def downgrade() -> None:
    op.drop_constraint('ck_hardcoded_paths_status', 'hardcoded_paths', type_='check')
    for column in ('recommendation', 'status', 'actual_usage', 'detected_by'):
        op.drop_column('hardcoded_paths', column)
