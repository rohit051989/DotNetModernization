"""execution and step status WAITING: a step that waits for something outside the platform pauses the execution

Revision ID: b7e4c2a9d1f6
Revises: 0a9e3c7d5b21
Create Date: 2026-12-02 12:00:00

The LLM category mapping (docs/38-PATH-CLASSIFICATION.md Part F) is a workflow step that waits for the agent's answers:
the execution pauses there, WAITING, and app.workflow.waiting continues it in the same execution.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'b7e4c2a9d1f6'
down_revision: Union[str, Sequence[str], None] = '0a9e3c7d5b21'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BEFORE = ('STARTING', 'STARTED', 'COMPLETED', 'FAILED', 'STOPPING', 'STOPPED', 'ABANDONED', 'UNKNOWN')
AFTER = ('STARTING', 'STARTED', 'COMPLETED', 'FAILED', 'STOPPING', 'STOPPED', 'ABANDONED', 'WAITING', 'UNKNOWN')
TABLES = {'wf_job_executions': 'ck_wf_job_executions_batch_status',
          'wf_step_executions': 'ck_wf_step_executions_batch_status'}


def _set(values: tuple) -> None:
    for table, name in TABLES.items():
        op.drop_constraint(name, table, type_='check')
        op.create_check_constraint(name, table, f"batch_status IN {values}")


def upgrade() -> None:
    _set(AFTER)


def downgrade() -> None:
    # A waiting execution cannot be kept without its status: it is stopped first.
    op.execute("UPDATE wf_step_executions SET batch_status = 'STOPPED' WHERE batch_status = 'WAITING'")
    op.execute("UPDATE wf_job_executions SET batch_status = 'STOPPED' WHERE batch_status = 'WAITING'")
    _set(BEFORE)
