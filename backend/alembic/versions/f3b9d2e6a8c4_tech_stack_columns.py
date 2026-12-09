"""nullable tech stack columns (NULL means legacy, which is .NET)

- projects, project_packages, package_assessments, package_lookup_cache, extractors, resolution_derivations:
  tech_stack_id, nullable, no default, referring to tech_stacks.id. Every existing row stays NULL until the one-time
  assignment script, so nothing about an existing .NET project, package or run changes.
- engagements.target_runtimes (JSONB, nullable): the target per tech stack. target_framework and its net10.0 default
  are untouched and keep working.
- repositories.tech_stacks (JSONB, nullable): the stacks found in the repository, for the list's filter.

The artifactory's repository type is not here: an engagement's artifactories are stored inside the engagement, not in a
table of their own, so that change is made where they are stored.

Only adds.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'f3b9d2e6a8c4'
down_revision: Union[str, None] = 'e1a7c3d9b5f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ('projects', 'project_packages', 'package_assessments', 'package_lookup_cache', 'extractors',
          'resolution_derivations')


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column('tech_stack_id', sa.Text(), nullable=True))
        op.create_foreign_key(f'fk_{table}_tech_stack', table, 'tech_stacks', ['tech_stack_id'], ['id'])
    op.create_index('ix_projects_tech_stack', 'projects', ['repository_id', 'tech_stack_id'])
    op.add_column('engagements', sa.Column('target_runtimes', postgresql.JSONB(), nullable=True))
    op.add_column('repositories', sa.Column('tech_stacks', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('repositories', 'tech_stacks')
    op.drop_column('engagements', 'target_runtimes')
    op.drop_index('ix_projects_tech_stack', table_name='projects')
    for table in reversed(TABLES):
        op.drop_constraint(f'fk_{table}_tech_stack', table, type_='foreignkey')
        op.drop_column(table, 'tech_stack_id')
