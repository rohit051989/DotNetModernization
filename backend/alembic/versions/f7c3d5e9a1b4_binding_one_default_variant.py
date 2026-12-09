"""exactly one default variant per active binding

docs/DATA-MODEL-MULTI-TECH-STACK.html, sections 6 and "Migrations", step 6: the default-resolution rule
(b3e1c7a2d9f4) extended, additively, to bindings. For each live, active binding of an active item that has any live, active
variant, exactly one live variant is the default, and it is active. A constraint trigger deferred to commit, so a default can
move between variants inside one transaction, checked per touched (item, tech stack) from resolution_tech_stack_variants
(insert, update, delete) and item_tech_stack_bindings (insert, update: restoring or reactivating a binding).

A binding with no variant yet has nothing to default to and is not checked, and an item with no binding keeps the old check
and nothing else: every legacy item is untouched. Creating the trigger checks no existing row (there is none: the tables are
new). `python -m app.items.catalog_seed --check-defaults` lists any binding without exactly one.
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'f7c3d5e9a1b4'
down_revision: Union[str, None] = 'e6a2b4d8c0f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FUNCTION = r"""
CREATE FUNCTION check_binding_one_default() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE
    target_item TEXT;
    target_stack TEXT;
    live INT;
    defaults INT;
    inactive_defaults INT;
BEGIN
    IF TG_OP = 'DELETE' THEN
        target_item := OLD.item_id;
        target_stack := OLD.tech_stack_id;
    ELSE
        target_item := NEW.item_id;
        target_stack := NEW.tech_stack_id;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM catalog_items i JOIN item_tech_stack_bindings b ON b.item_id = i.id
         WHERE i.id = target_item AND i.deleted_at IS NULL AND i.status = 'active'
           AND b.tech_stack_id = target_stack AND b.deleted_at IS NULL AND b.status = 'active') THEN
        RETURN NULL;
    END IF;
    SELECT count(*) FILTER (WHERE status = 'active'),
           count(*) FILTER (WHERE is_default),
           count(*) FILTER (WHERE is_default AND status <> 'active')
      INTO live, defaults, inactive_defaults
      FROM resolution_tech_stack_variants
     WHERE item_id = target_item AND tech_stack_id = target_stack AND deleted_at IS NULL;
    IF live > 0 AND (defaults <> 1 OR inactive_defaults > 0) THEN
        RAISE EXCEPTION 'item % on tech stack % must have exactly one live, active default variant (has % default(s), % not active)',
            target_item, target_stack, defaults, inactive_defaults
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_resolution_variants_one_default';
    END IF;
    RETURN NULL;
END
$fn$;
"""


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_resolution_variants_one_default
        AFTER INSERT OR UPDATE OR DELETE ON resolution_tech_stack_variants
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_binding_one_default()
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_item_bindings_one_default
        AFTER INSERT OR UPDATE ON item_tech_stack_bindings
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_binding_one_default()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_item_bindings_one_default ON item_tech_stack_bindings")
    op.execute("DROP TRIGGER trg_resolution_variants_one_default ON resolution_tech_stack_variants")
    op.execute("DROP FUNCTION check_binding_one_default()")
