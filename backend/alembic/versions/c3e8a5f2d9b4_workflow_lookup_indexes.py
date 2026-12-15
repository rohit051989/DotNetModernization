"""workflow lookup indexes: wf_artifacts, wf_job_executions and the repository key of wf_job_instances

Adds six non-unique indexes and nothing else. No column, constraint or row changes, so an existing installation
upgrades in place with all its data.

- wf_artifacts (step_execution_id): artifacts of one step execution (a foreign key with no index until now).
- wf_job_executions (job_instance_id, created_at DESC): one instance's runs, newest first (a foreign key with no index).
- wf_job_executions (created_at DESC): the newest runs, across instances or for one engagement.
- wf_job_executions (batch_status, created_at DESC): runs in a state (start-up failing STARTING/STARTED, WAITING, ...).
- wf_job_instances ((parameters ->> 'repository_id')): the instances of one repository.
- wf_job_instances ((parameters ->> 'engagement_id')): the instances of one engagement. Besides the lookup it gives the
  planner statistics for that expression; without them it estimates 15 instances where there are 300 and picks a
  slower plan for the engagement's execution list.

Chosen from before-and-after query plans on synthetic data, each kept index changing at least one plan.

A plain CREATE INDEX blocks writes to its table while it builds. These tables are small (seconds); run the admin's
bootstrap while no job is running.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3e8a5f2d9b4'
down_revision: Union[str, None] = 'b8d4f1a6c2e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index('ix_wf_artifacts_step_execution_id', 'wf_artifacts', ['step_execution_id'])
    op.create_index('ix_wf_job_executions_job_instance_id_created_at', 'wf_job_executions',
                    ['job_instance_id', sa.text('created_at DESC')])
    op.create_index('ix_wf_job_executions_created_at', 'wf_job_executions', [sa.text('created_at DESC')])
    op.create_index('ix_wf_job_executions_batch_status_created_at', 'wf_job_executions',
                    ['batch_status', sa.text('created_at DESC')])
    op.create_index('ix_wf_job_instances_repository_id', 'wf_job_instances',
                    [sa.text("(parameters ->> 'repository_id')")])
    op.create_index('ix_wf_job_instances_engagement_id', 'wf_job_instances',
                    [sa.text("(parameters ->> 'engagement_id')")])


def downgrade() -> None:
    op.drop_index('ix_wf_job_instances_engagement_id', table_name='wf_job_instances')
    op.drop_index('ix_wf_job_instances_repository_id', table_name='wf_job_instances')
    op.drop_index('ix_wf_job_executions_batch_status_created_at', table_name='wf_job_executions')
    op.drop_index('ix_wf_job_executions_created_at', table_name='wf_job_executions')
    op.drop_index('ix_wf_job_executions_job_instance_id_created_at', table_name='wf_job_executions')
    op.drop_index('ix_wf_artifacts_step_execution_id', table_name='wf_artifacts')
