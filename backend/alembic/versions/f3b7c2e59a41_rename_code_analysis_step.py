"""rename code-analysis to unused-code-and-vulnerability-analysis

Revision ID: f3b7c2e59a41
Revises: c8e4a1f7d3b9
Create Date: 2026-11-26 10:00:00.000000

17-LIFECYCLE-STEPS.md v2.7 renames step 8. The step's work is unchanged: it
reports unused code and the code vulnerabilities no other step reports, and
"Code analysis" said neither.

A step_name is never edited in place (17-LIFECYCLE-STEPS.md, "Renumbering and
slug stability"): step_policies has a foreign key onto it, and every past run
recorded the name it ran as in wf_step_executions. So this follows the same
insert-new -> repoint -> soft-delete-old sequence as e5c1d7a93f20:

- the new step_name is inserted as a bare stub, because step_policies must be
  able to point at it before the seed fills in its descriptive fields from
  lifecycle_steps.yaml and its contract from the registration file;
- step_policies rows move to the new name, since a policy is forward-looking;
- code-analysis is soft-deleted with superseded_by set, so it leaves the step
  list but still resolves by name. wf_step_executions is deliberately NOT
  repointed: history records what ran, under the name it ran as.

The artifact the step produces is renamed with it, so its type matches the
step that writes it. Existing rows are updated in place (CLAUDE.md rule 15:
an upgrade keeps a client's data working), which keeps every stored scan
readable on the repository page.

result_contents is deliberately NOT rewritten. It is keyed by the checksum of
the artifact's own bytes, so editing the JSON inside would make every stored
checksum wrong. An artifact written before this migration therefore still
carries "artifactType": "code-analysis" in its content; nothing reads that
field, which is why the column is the one that matters.

On a fresh database there is no code-analysis row and no artifact to move:
the rename is skipped and the seed registers the new name directly.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3b7c2e59a41'
down_revision: Union[str, None] = 'c8e4a1f7d3b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SPEC = "17-LIFECYCLE-STEPS.md v2.7"
OLD_STEP = "code-analysis"
NEW_STEP = "unused-code-and-vulnerability-analysis"
NEW_DISPLAY_NAME = "Unused code & vulnerability analysis"
OLD_NO = 8

_STUB_CONFIG = '{"exit_status": "NOT_IMPLEMENTED", "message": "Awaiting implementation by platform team"}'

# Where the artifact type is recorded. result_contents is not here on purpose: see the module docstring.
_ARTIFACT_TABLES = ("wf_artifacts", "result_artifacts")


def _exists(conn, step_name: str) -> bool:
    return conn.execute(
        sa.text("SELECT 1 FROM wf_step_registrations WHERE step_name = :s"), {"s": step_name}
    ).first() is not None


def _insert_stub(conn, step_name: str, step_no: int, display_name: str) -> None:
    conn.execute(
        sa.text(
            """
            INSERT INTO wf_step_registrations (
                step_name, lifecycle_step_no, display_name, owner_code, version,
                adapter_type, adapter_config, consumes, produces,
                implementation_status, viewpoint
            ) VALUES (
                :step_name, :step_no, :display_name, 'P', '0.0.0',
                'stub', CAST(:config AS JSONB), '[]'::jsonb, '[]'::jsonb,
                'stub', 'DEVELOPMENT'
            )
            ON CONFLICT (step_name) DO NOTHING
            """
        ),
        {"step_name": step_name, "step_no": step_no, "display_name": display_name, "config": _STUB_CONFIG},
    )


def _repoint_policies(conn, from_name: str, to_name: str) -> None:
    """Moves step_policies rows to the new name, leaving behind any row whose scope the new name already
    holds: the partial unique indexes would reject a second one, and the old registration still resolves."""
    conn.execute(
        sa.text(
            """
            UPDATE step_policies p SET step_name = :to_name, updated_at = now()
            WHERE p.step_name = :from_name
              AND NOT EXISTS (
                SELECT 1 FROM step_policies q
                WHERE q.step_name = :to_name
                  AND q.engagement_id IS NOT DISTINCT FROM p.engagement_id
              )
            """
        ),
        {"from_name": from_name, "to_name": to_name},
    )


def _rename_artifacts(conn, from_type: str, to_type: str) -> None:
    for table in _ARTIFACT_TABLES:
        conn.execute(
            sa.text(f"UPDATE {table} SET artifact_type = :to_type WHERE artifact_type = :from_type"),
            {"from_type": from_type, "to_type": to_type},
        )


def upgrade() -> None:
    conn = op.get_bind()

    if _exists(conn, OLD_STEP):
        _insert_stub(conn, NEW_STEP, OLD_NO, NEW_DISPLAY_NAME)
        _repoint_policies(conn, OLD_STEP, NEW_STEP)
        conn.execute(
            sa.text(
                """
                UPDATE wf_step_registrations
                SET deleted_at = now(), deleted_by = :deleted_by,
                    superseded_by = :new_name, retired_reason = :reason,
                    lifecycle_step_no = NULL, updated_at = now()
                WHERE step_name = :old_name
                """
            ),
            {
                "old_name": OLD_STEP,
                "new_name": NEW_STEP,
                "deleted_by": "renamed to '" + NEW_STEP + "' (migration " + revision + ")",
                "reason": "Former step " + str(OLD_NO) + "; renamed to '" + NEW_STEP + "' in " + SPEC,
            },
        )

    _rename_artifacts(conn, OLD_STEP, NEW_STEP)


def downgrade() -> None:
    conn = op.get_bind()

    _rename_artifacts(conn, NEW_STEP, OLD_STEP)

    if not _exists(conn, OLD_STEP):
        # Nothing was renamed on the way up: the new name is the seed's own, and stays.
        return
    _repoint_policies(conn, NEW_STEP, OLD_STEP)
    conn.execute(
        sa.text(
            """
            UPDATE wf_step_registrations
            SET deleted_at = NULL, deleted_by = NULL, superseded_by = NULL,
                retired_reason = NULL, lifecycle_step_no = :step_no, updated_at = now()
            WHERE step_name = :old_name
            """
        ),
        {"old_name": OLD_STEP, "step_no": OLD_NO},
    )
    conn.execute(sa.text("DELETE FROM wf_step_registrations WHERE step_name = :s"), {"s": NEW_STEP})
