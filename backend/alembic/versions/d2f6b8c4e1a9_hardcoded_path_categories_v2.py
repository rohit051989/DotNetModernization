"""hardcoded paths: the categories by what the code does with a path (12, "... Location"), and the LLM's reason

- The categories (backend/app/paths/path_categories.json) are now 12, each named for what the application does with
  the path, never for how the path is written (docs/38-PATH-CLASSIFICATION.md Part B): Static Content becomes File
  Read Location (FILE_READ), Data Storage becomes File Write Location (FILE_WRITE), Network / Shared becomes File
  Exchange Location (FILE_EXCHANGE), and Executable / Runtime splits into Executable Location (EXECUTABLE) and
  Application Run-time Location (APP_RUNTIME, a path resolved at run time). Existing rows and engagement decisions
  move to the new ids; rescan to refresh their recommendation.
- hardcoded_paths gains llm_category_reason: why the LLM chose the category.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd2f6b8c4e1a9'
down_revision: Union[str, None] = 'c1e5a7b9d3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RENAMED = {"STATIC_CONTENT": "FILE_READ", "DATA_STORAGE": "FILE_WRITE", "NETWORK_SHARED": "FILE_EXCHANGE"}
RUN_TIME_TYPES = "('CONTENT_ROOT', 'WEB_ROOT', 'BASE_DIRECTORY', 'SPECIAL_FOLDER', 'MAP_PATH', 'ENVIRONMENT_VARIABLE')"


def upgrade() -> None:
    op.add_column('hardcoded_paths', sa.Column('llm_category_reason', sa.Text(), nullable=True))
    for column in ('category', 'rule_category'):
        for old, new in RENAMED.items():
            op.execute(f"UPDATE hardcoded_paths SET {column} = '{new}' WHERE {column} = '{old}'")
        op.execute(f"UPDATE hardcoded_paths SET {column} = CASE WHEN path_type IN {RUN_TIME_TYPES} THEN 'APP_RUNTIME' "
                   f"ELSE 'EXECUTABLE' END WHERE {column} = 'EXECUTABLE_RUNTIME'")
    for old, new in {**RENAMED, "EXECUTABLE_RUNTIME": "EXECUTABLE"}.items():
        op.execute(f"UPDATE engagement_path_decisions SET category = '{new}' WHERE category = '{old}'")


def downgrade() -> None:
    for column in ('category', 'rule_category'):
        for old, new in RENAMED.items():
            op.execute(f"UPDATE hardcoded_paths SET {column} = '{old}' WHERE {column} = '{new}'")
        op.execute(f"UPDATE hardcoded_paths SET {column} = 'EXECUTABLE_RUNTIME' "
                   f"WHERE {column} IN ('EXECUTABLE', 'APP_RUNTIME')")
    for old, new in RENAMED.items():
        op.execute(f"UPDATE engagement_path_decisions SET category = '{old}' WHERE category = '{new}'")
    op.execute("DELETE FROM engagement_path_decisions WHERE category = 'APP_RUNTIME'")
    op.execute("UPDATE engagement_path_decisions SET category = 'EXECUTABLE_RUNTIME' WHERE category = 'EXECUTABLE'")
    op.drop_column('hardcoded_paths', 'llm_category_reason')
