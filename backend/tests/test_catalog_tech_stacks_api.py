"""The catalog API for an item's per tech stack data: bindings, variants and signal support
(app.routers.catalog_tech_stacks). Route handlers are plain functions, called with a session inside one rolled-back
transaction, like the other catalog tests (tests/test_item_catalog.py).
"""
import types
import unittest
from unittest import mock

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app import models
from app.db import engine
from app.items import schemas as s
from app.items import tech_stack_schemas as t
from app.routers import catalog_items, catalog_tech_stacks as api

ITEM = "react-api-sample"
RES_A, RES_B = "react-api-sample-a", "react-api-sample-b"
DETECTION = {"match": {"all": [{"id": "v", "signal": {"name": "REACT_VERSION"}}]}}


class AppImports(unittest.TestCase):
    def test_the_whole_app_imports_and_serves_the_tech_stack_routes(self):
        import app.main as main  # a syntax error in any router fails here, not only when the server starts
        paths = {route.path for route in main.app.routes}
        self.assertIn("/api/catalog/items/{item_id}/tech-stacks/{tech_stack_id}", paths)
        self.assertIn("/api/catalog/tech-stacks/{tech_stack_id}/signal-support/{signal_name}", paths)


class ItemsOnEnabledStacks(unittest.TestCase):
    """With only .NET switched on, the catalog list has no item bound only to another stack."""

    ITEMS = [types.SimpleNamespace(id=i, tech_stacks=stacks) for i, stacks in
             (("legacy", []), ("dotnet", ["dotnet"]), ("react", ["npm"]), ("both", ["dotnet", "npm"]))]

    def shown(self, enabled: list[str]) -> list[str]:
        from app.techstacks import registry as stack_registry
        fake = types.SimpleNamespace(ids=lambda: enabled)
        with mock.patch.object(stack_registry, "registry", lambda: fake):
            return [i.id for i in catalog_items._on_enabled_stacks(self.ITEMS)]

    def test_a_react_only_item_is_hidden_while_npm_is_off(self):
        self.assertEqual(self.shown(["dotnet"]), ["legacy", "dotnet", "both"])

    def test_it_is_back_when_npm_is_on(self):
        self.assertEqual(self.shown(["dotnet", "npm"]), ["legacy", "dotnet", "react", "both"])


class RepositoriesOnEnabledStacks(unittest.TestCase):
    """A repository of a stack that is switched off is hidden (app.techstacks.filters.on_enabled_stacks)."""

    def shown(self, enabled: list[str]) -> list[bool]:
        from app.techstacks import filters, registry as stack_registry
        fake = types.SimpleNamespace(ids=lambda: enabled)
        with mock.patch.object(stack_registry, "registry", lambda: fake):
            return [filters.on_enabled_stacks(x) for x in (None, [], ["dotnet"], ["npm"], ["dotnet", "npm"])]

    def test_only_dotnet_on_hides_a_react_repository(self):
        self.assertEqual(self.shown(["dotnet"]), [True, True, True, False, True])

    def test_npm_on_shows_it(self):
        self.assertEqual(self.shown(["dotnet", "npm"]), [True] * 5)


class CatalogTechStackApi(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.outer = self.connection.begin()
        self.db = Session(bind=self.connection, join_transaction_mode="create_savepoint")
        catalog_items.create_item(s.CatalogItemCreate(
            id=ITEM, name="API sample", scope="application", category="framework", detection=DETECTION), db=self.db)
        for rid, default in ((RES_A, True), (RES_B, False)):
            catalog_items.create_resolution(ITEM, s.ResolutionCreate(
                id=rid, name=rid, consumer_impact="low", effort="low", is_default=default), db=self.db)

    def tearDown(self):
        self.db.close()
        self.outer.rollback()
        self.connection.close()

    # A route called as a plain function gets its `Query(...)` defaults as objects, not values: the tests pass
    # include_deleted and deleted_by explicitly, as the other catalog tests do.
    def assert_http(self, status: int, code: str, fn, *args, **kwargs):
        with self.assertRaises(HTTPException) as ctx:
            fn(*args, **kwargs)
        self.assertEqual(ctx.exception.status_code, status)
        self.assertIn(code, [d.get("code") for d in ctx.exception.detail], ctx.exception.detail)

    def bind(self, stack="npm", if_match="0", **extra):
        return api.put_binding(ITEM, stack, t.BindingWrite(detection=DETECTION, **extra), db=self.db, if_match=if_match)

    def variant(self, rid, stack="npm", item_version=None, **fields):
        version = item_version if item_version is not None else str(self.db.get(models.CatalogItem, ITEM).edit_version)
        return api.put_variant(ITEM, stack, rid, t.VariantWrite(**fields), db=self.db, if_match=version)

    # ---------- the tech stacks and which are switched on ----------

    def stacks(self):
        return {row.id: row.enabled for row in api.list_tech_stacks(db=self.db)}

    def test_only_dotnet_is_enabled_by_default(self):
        from unittest import mock
        from app.config import settings
        from app.techstacks import registry as stack_registry
        stack_registry.reset_registry()
        try:
            with mock.patch.object(settings, "enabled_tech_stacks", ""):
                self.assertEqual(self.stacks(), {"dotnet": True, "npm": False})
        finally:
            stack_registry.reset_registry()

    def test_npm_is_enabled_when_the_switch_names_it_and_its_pack_is_there(self):
        from unittest import mock
        from app.config import settings
        from app.techstacks import registry as stack_registry
        stack_registry.reset_registry()
        try:
            with mock.patch.object(settings, "enabled_tech_stacks", "npm"):
                self.assertEqual(self.stacks(), {"dotnet": True, "npm": True})
        finally:
            stack_registry.reset_registry()

    # ---------- bindings ----------

    def planned(self):
        """The npm extractor not shipped yet: the state in which a new binding is not ready (it is shipped in the
        repository's seed, and REACT_VERSION already has support)."""
        from app.items import readiness
        self.db.get(models.Extractor, "NpmProjectExtractor").status = "planned"
        readiness.refresh_readiness(self.db)

    def test_a_binding_is_created_with_version_one_and_replaced_with_the_version_it_names(self):
        self.planned()
        created = self.bind().binding
        self.assertEqual((created.tech_stack_id, created.edit_version, created.state), ("npm", 1, "not_ready"))
        self.assertEqual(self.bind(if_match="1").binding.edit_version, 2)

    def test_an_edit_that_names_no_version_or_a_stale_one_is_refused(self):
        self.assert_http(428, "VERSION_REQUIRED", self.bind, if_match=None)
        self.bind()
        self.assert_http(409, "STALE_COPY", self.bind, if_match="0")

    def test_an_unknown_tech_stack_and_a_computed_field_are_refused(self):
        self.assert_http(404, "NOT_FOUND", self.bind, stack="cobol")
        with self.assertRaises(ValidationError):
            t.BindingWrite(detection=DETECTION, state="ready")

    def test_the_binding_lists_and_reads_with_its_signal_support(self):
        self.bind()
        api.put_support("npm", "REACT_VERSION", t.SupportWrite(extractor_name="NpmProjectExtractor",
                                                               introduced_in_version="1.0.0"), db=self.db)
        listed = api.list_bindings(ITEM, include_deleted=False, db=self.db)
        self.assertEqual([b.tech_stack_id for b in listed], ["npm"])
        self.assertEqual([x.signal_name for x in api.get_binding(ITEM, "npm", include_deleted=False, db=self.db).signal_support],
                         ["REACT_VERSION"])

    def test_a_soft_deleted_binding_disappears_and_is_restored_not_replaced(self):
        self.bind()
        api.delete_binding(ITEM, "npm", deleted_by="tester", db=self.db)
        self.assertEqual(api.list_bindings(ITEM, include_deleted=False, db=self.db), [])
        self.assert_http(409, "DELETED", self.bind, if_match="1")
        api.restore_binding(ITEM, "npm", db=self.db)
        self.assertEqual([b.tech_stack_id for b in api.list_bindings(ITEM, include_deleted=False, db=self.db)], ["npm"])

    def test_deleting_a_binding_hides_its_variants_too(self):
        self.bind()
        self.variant(RES_A, is_default=True)
        api.delete_binding(ITEM, "npm", deleted_by="tester", db=self.db)
        variant = self.db.get(models.ResolutionTechStackVariant, (RES_A, "npm"))
        self.assertIsNotNone(variant.deleted_at)

    # ---------- variants ----------

    def test_a_variant_needs_a_live_binding_and_a_resolution_of_the_item(self):
        self.assert_http(404, "NOT_FOUND", self.variant, RES_A)  # no binding yet
        self.bind()
        self.assert_http(404, "NOT_FOUND", self.variant, "not-a-resolution")

    def test_only_one_default_variant_per_stack_and_make_default_moves_it(self):
        self.bind()
        self.variant(RES_A, is_default=True)
        self.assert_http(409, "DEFAULT_EXISTS", self.variant, RES_B, is_default=True)
        self.variant(RES_B)
        moved = api.make_variant_default(ITEM, "npm", RES_B, db=self.db)
        self.assertTrue(moved.is_default)
        self.assertFalse(self.db.get(models.ResolutionTechStackVariant, (RES_A, "npm")).is_default)

    def test_the_default_variant_cannot_be_unset_or_deleted_while_others_exist(self):
        self.bind()
        self.variant(RES_A, is_default=True)
        self.variant(RES_B)
        self.assert_http(409, "DEFAULT_MUST_STAY", self.variant, RES_A, is_default=False)
        self.assert_http(409, "DEFAULT_MUST_STAY", api.delete_variant, ITEM, "npm", RES_A, deleted_by="tester", db=self.db)
        api.delete_variant(ITEM, "npm", RES_B, deleted_by="tester", db=self.db)
        api.restore_variant(ITEM, "npm", RES_B, db=self.db)
        self.assertIsNone(self.db.get(models.ResolutionTechStackVariant, (RES_B, "npm")).deleted_at)

    def test_a_stale_item_version_refuses_a_variant_edit(self):
        self.bind()
        self.assert_http(409, "STALE_COPY", self.variant, RES_A, item_version="1", is_default=True)

    # ---------- signal support and readiness ----------

    def test_support_names_a_registered_signal_and_an_extractor_of_that_stack(self):
        ok = t.SupportWrite(extractor_name="NpmProjectExtractor", introduced_in_version="1.0.0")
        self.assert_http(422, "SIGNAL_NOT_REGISTERED", api.put_support, "npm", "NOT_A_SIGNAL", ok, db=self.db)
        self.assert_http(422, "EXTRACTOR_NOT_DECLARED", api.put_support, "npm", "REACT_VERSION",
                         t.SupportWrite(extractor_name="NoSuchExtractor", introduced_in_version="1.0.0"), db=self.db)
        self.assert_http(422, "EXTRACTOR_OTHER_STACK", api.put_support, "dotnet", "REACT_VERSION", ok, db=self.db)
        with self.assertRaises(ValidationError):
            t.SupportWrite(extractor_name="NpmProjectExtractor", introduced_in_version="one")

    def test_declaring_support_for_a_shipped_extractor_makes_the_binding_and_the_item_ready(self):
        self.planned()
        self.bind()
        self.db.get(models.Extractor, "NpmProjectExtractor").status = "implemented"
        self.assertEqual(self.db.get(models.CatalogItem, ITEM).state, "not_ready")
        api.put_support("npm", "REACT_VERSION", t.SupportWrite(extractor_name="NpmProjectExtractor",
                                                               introduced_in_version="1.0.0"), db=self.db)
        self.assertEqual(self.db.get(models.ItemTechStackBinding, (ITEM, "npm")).state, "ready")
        self.assertEqual(self.db.get(models.CatalogItem, ITEM).state, "ready")


if __name__ == "__main__":
    unittest.main()
