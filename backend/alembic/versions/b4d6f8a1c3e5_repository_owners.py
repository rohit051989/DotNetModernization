"""repository owners: several owners per repository, each with their own scope and conversions

- repository_owners: who owns each repository (several may), who added each one, from which machine and when. Each
  repository's current owner (repositories.owner_user_id) becomes its first owner; that column is kept, unchanged and
  no longer read. repositories.owners_version: the owner list's version for the edit check (app.auth.versions).
- conversion_scopes: one row per repository and owner. A surrogate id becomes the key; owner_user_id is filled with the
  repository's current owner, so that owner keeps the repository's scope. A repository with no owner keeps its row with
  no owner, unused.
- repository_conversions: every conversion's number, owner and machine, so numbers are unique across a repository's
  owners and machines (app.engine.numbers). Conversions prepared before are added by their machine when it next
  publishes them.
- conversion_results: one row per repository and publishing machine, so each owner's machine publishes its own
  conversions without overwriting another's. A row with no machine gets ''.

Only adds and widens: every existing row keeps its values (CLAUDE.md rule 15).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'b4d6f8a1c3e5'
down_revision: Union[str, None] = 'a3c5e7f9b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'repository_owners',
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'),
                  primary_key=True),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('added_by', sa.Text(), nullable=True),
        sa.Column('added_on', sa.Text(), nullable=True),
        sa.Column('added_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute("INSERT INTO repository_owners (repository_id, user_id, added_by) "
               "SELECT id, owner_user_id, 'its owner before several owners' FROM repositories WHERE owner_user_id IS NOT NULL")
    op.add_column('repositories', sa.Column('owners_version', sa.Integer(), nullable=False, server_default='0'))

    op.add_column('conversion_scopes', sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False,
                                                 server_default=sa.func.gen_random_uuid()))
    op.add_column('conversion_scopes', sa.Column('owner_user_id', postgresql.UUID(as_uuid=True),
                                                 sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=True))
    op.execute("UPDATE conversion_scopes s SET owner_user_id = r.owner_user_id FROM repositories r "
               "WHERE r.id = s.repository_id")
    op.drop_constraint('conversion_scopes_pkey', 'conversion_scopes', type_='primary')
    op.create_primary_key('conversion_scopes_pkey', 'conversion_scopes', ['id'])
    op.execute("CREATE UNIQUE INDEX uq_conversion_scopes_repository_owner ON conversion_scopes "
               "(repository_id, owner_user_id) NULLS NOT DISTINCT")

    op.create_table(
        'repository_conversions',
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('repositories.id', ondelete='CASCADE'),
                  primary_key=True),
        sa.Column('number', sa.Integer(), primary_key=True),
        sa.Column('owner_user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('hostname', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.execute("UPDATE conversion_results SET published_host = '' WHERE published_host IS NULL")
    op.alter_column('conversion_results', 'published_host', existing_type=sa.Text(), nullable=False, server_default='')
    op.drop_constraint('conversion_results_pkey', 'conversion_results', type_='primary')
    op.create_primary_key('conversion_results_pkey', 'conversion_results', ['repository_id', 'published_host'])


def downgrade() -> None:
    op.drop_constraint('conversion_results_pkey', 'conversion_results', type_='primary')
    op.execute("DELETE FROM conversion_results a USING conversion_results b WHERE a.repository_id = b.repository_id "
               "AND a.published_at < b.published_at")
    op.create_primary_key('conversion_results_pkey', 'conversion_results', ['repository_id'])
    op.alter_column('conversion_results', 'published_host', existing_type=sa.Text(), nullable=True, server_default=None)
    op.drop_table('repository_conversions')
    op.execute("DROP INDEX uq_conversion_scopes_repository_owner")
    op.drop_constraint('conversion_scopes_pkey', 'conversion_scopes', type_='primary')
    op.execute("DELETE FROM conversion_scopes s USING repositories r WHERE r.id = s.repository_id "
               "AND s.owner_user_id IS DISTINCT FROM r.owner_user_id")
    op.create_primary_key('conversion_scopes_pkey', 'conversion_scopes', ['repository_id'])
    op.drop_column('conversion_scopes', 'owner_user_id')
    op.drop_column('conversion_scopes', 'id')
    op.drop_column('repositories', 'owners_version')
    op.drop_table('repository_owners')
