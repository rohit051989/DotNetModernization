"""code-analysis vocabulary: signal type DIAGNOSTIC and catalog category code-quality

Revision ID: c8e4a1f7d3b9
Revises: e7a2c9d4b1f6
Create Date: 2026-11-20

The code-analysis step (38-CODE-ANALYSIS.md) writes its findings into fingerprint_signals as a new signal type,
DIAGNOSTIC: a finding of a compiler or analyzer rule over the compiled code. Its catalog items sit in a new category,
code-quality. Widens three CHECK constraints; nothing else changes. Its results reach the database through the
results store (app.results), which needs no new table.

Only widens. The downgrade restores the old constraints, and refuses (through them) while any row uses a new value,
rather than silently deleting data.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'c8e4a1f7d3b9'
down_revision: Union[str, None] = 'e7a2c9d4b1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD_TYPES = (
    "'ATTRIBUTE', 'BASE_CLASS', 'FILE_PRESENCE', 'INVOCATION', 'CONFIG_ELEMENT', "
    "'PACKAGE', 'ASSEMBLY', 'NAMESPACE', 'ROUTE', 'ENTRY_POINT', 'API_INVOCATION', 'LITERAL'"
)
_NEW_TYPES = _OLD_TYPES + ", 'DIAGNOSTIC'"

_OLD_CATEGORIES = (
    "'hosting', 'logging', 'configuration', 'security', 'data-access', 'integration', 'packaging', 'dependencies', "
    "'framework'"
)
_NEW_CATEGORIES = _OLD_CATEGORIES + ", 'code-quality'"

# (table, column, constraint name, old values, new values)
_CONSTRAINTS = [
    ("fingerprint_signals", "signal_type", "ck_fingerprint_signals_type", _OLD_TYPES, _NEW_TYPES),
    ("signal_registry_entries", "type", "ck_signal_registry_entries_type", _OLD_TYPES, _NEW_TYPES),
    ("catalog_items", "category", "ck_catalog_items_category", _OLD_CATEGORIES, _NEW_CATEGORIES),
]


def _replace(new: bool) -> None:
    for table, column, name, old_values, new_values in _CONSTRAINTS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"{column} IN ({new_values if new else old_values})")


def upgrade() -> None:
    _replace(new=True)


def downgrade() -> None:
    _replace(new=False)
