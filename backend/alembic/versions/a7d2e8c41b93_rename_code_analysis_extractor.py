"""rename the CodeAnalysis extractor to UnusedCodeAndVulnerabilityAnalysis

Revision ID: a7d2e8c41b93
Revises: f3b7c2e59a41
Create Date: 2026-11-26 12:00:00.000000

The step was renamed in f3b7c2e59a41 (17-LIFECYCLE-STEPS.md v2.7); this moves the producer name it
writes its signals under, so the vocabulary matches the step. PascalCase, like every other extractor
(ApiUsageExtractor, ConfigurationExtractor), rather than the step's own hyphenated slug.

Signal registry 1.18.0 declares the fourteen signals under the new name. Rows already recorded under
the old one are moved here, so no fingerprint has to be rescanned and no signal becomes unclaimed:

- `extractors` keeps the declaration. `signal_registry_entries.expected_extractor` has a foreign key
  onto its name, so the new row is inserted before anything is repointed and the old row is removed
  last;
- `fingerprint_signals.extractor` carries the name on every signal a scan has ever written.

On a fresh database the old name was never used and there is nothing to move: the seed declares the
new one from extractors.yaml.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7d2e8c41b93'
down_revision: Union[str, None] = 'f3b7c2e59a41'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD = "CodeAnalysis"
NEW = "UnusedCodeAndVulnerabilityAnalysis"


def _move(conn, old: str, new: str) -> None:
    if conn.execute(sa.text("SELECT 1 FROM extractors WHERE name = :n"), {"n": old}).first() is None:
        return
    conn.execute(
        sa.text(
            """
            INSERT INTO extractors (name, description, status, emits, planned_emits, owner_team)
            SELECT :new, description, status, emits, planned_emits, owner_team FROM extractors WHERE name = :old
            ON CONFLICT (name) DO NOTHING
            """
        ),
        {"old": old, "new": new},
    )
    conn.execute(
        sa.text("UPDATE signal_registry_entries SET expected_extractor = :new WHERE expected_extractor = :old"),
        {"old": old, "new": new},
    )
    conn.execute(
        sa.text("UPDATE fingerprint_signals SET extractor = :new WHERE extractor = :old"),
        {"old": old, "new": new},
    )
    conn.execute(sa.text("DELETE FROM extractors WHERE name = :old"), {"old": old})


def upgrade() -> None:
    _move(op.get_bind(), OLD, NEW)


def downgrade() -> None:
    _move(op.get_bind(), NEW, OLD)
