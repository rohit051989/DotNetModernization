"""catalog_items.categories: an item's categories, in the catalog

One catalog item plus one category is one decision (docs/38-PATH-CLASSIFICATION.md Part I). The categories of
hardcoded paths move from backend/app/paths/path_categories.json into the catalog, on the hardcoded-windows-path item:
seeded from catalog_items.yaml, exported and imported with the catalog, edited by admins. An optional content field:
every item without categories keeps its seed baseline and its export unchanged. Run the catalog import after this
migration to fill it.

Only adds a column.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'e3a7c9b1d5f4'
down_revision: Union[str, None] = 'd2f6b8c4e1a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('catalog_items', sa.Column('categories', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('catalog_items', 'categories')
