"""The catalog's per tech stack data (docs/DATA-MODEL-MULTI-TECH-STACK.html, sections 3 and 7): bindings, variants and
signal support are exported in a `tech_stacks:` block, imported through baseline.seed_row (a reseed never overwrites an
edited row, rule 10), and absent for an item that has none, so every legacy item exports exactly as before.

Runs in this test run's own schema (tests/__init__.py), inside a rolled-back transaction.
"""
import copy
import unittest

import yaml
from sqlalchemy.orm import Session

from app import models
from app.db import engine
from app.items import baseline, catalog_export

ITEM = "react-sample-item"
RESOLUTION = "react-sample-item-modernize"
# As the catalog stores a detection: import fills in the empty groups, so an export returns exactly this.
DETECTION = {"match": {"all": [{"id": "version", "signal": {"name": "REACT_VERSION"}}], "any": [], "atLeast": [],
                       "none": [], "metadata": []}}

DOCUMENT = {
    "id": ITEM, "name": "Sample React item", "description": "A sample.", "scope": "application", "category": "framework",
    "detection": DETECTION, "excluded_roles": [], "owner_team": None, "status": "active", "deleted": False,
    "resolutions": [{
        "id": RESOLUTION, "name": "Modernize", "description": "d", "target_description": "t",
        "consumer_impact": "low", "effort": "low", "is_default": True, "linux_compatible": True,
        "container_ready": True, "notes": None, "status": "active", "deleted": False, "derivations": [],
    }],
    "tech_stacks": {"npm": {
        "detection": DETECTION, "status": "active", "deleted": False,
        "engine_guidance": "Upgrade react and react-dom together.",
        "variants": {RESOLUTION: {
            "is_default": True, "linux_compatible": True, "container_ready": True, "status": "active",
            "deleted": False, "target_description": "React 18", "effort": "medium", "consumer_impact": "low"}},
        "signal_support": {"REACT_VERSION": {"extractor_name": "NpmProjectExtractor", "introduced_in_version": "1.0.0"}},
    }},
}


def files(document=DOCUMENT) -> dict[str, str]:
    return {f"{document['id']}.yaml": catalog_export.render(document)}


class CatalogTechStacks(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.outer = self.connection.begin()
        self.db = Session(bind=self.connection, join_transaction_mode="create_savepoint")

    def tearDown(self):
        self.db.close()
        self.outer.rollback()
        self.connection.close()

    def counts(self):
        return (self.db.query(models.ItemTechStackBinding).count(),
                self.db.query(models.ResolutionTechStackVariant).count(),
                self.db.query(models.SignalTechStackSupport).count())

    def test_an_import_creates_the_binding_its_variant_and_the_signal_support_with_baselines(self):
        from app.items import readiness
        # With the extractor not shipped, readiness is not_ready whatever the file says: it is computed, never read.
        self.db.get(models.Extractor, "NpmProjectExtractor").status = "planned"
        readiness.refresh_readiness(self.db)
        before = self.counts()
        report = catalog_export.import_files(self.db, files())
        # One binding and one variant more; the signal's support already exists (the React items read it).
        self.assertEqual(tuple(after - was for after, was in zip(self.counts(), before)), (1, 1, 0))
        for label in ("item_tech_stack_bindings react-sample-item / npm",
                      "resolution_tech_stack_variants react-sample-item-modernize / npm"):
            self.assertIn(label, report["inserted"])
        # The support row is already there (a React item reads the same signal) and the file agrees with it.
        self.assertNotIn("signal_tech_stack_support REACT_VERSION / npm", report["inserted"])
        self.assertEqual(report["conflicts"], [])
        binding = self.db.get(models.ItemTechStackBinding, (ITEM, "npm"))
        self.assertIsNotNone(binding.seeded_hash)
        self.assertEqual(binding.state, "not_ready")  # readiness is computed later, never taken from a file

    def test_an_export_returns_the_block_and_a_reimport_changes_nothing(self):
        catalog_export.import_files(self.db, files())
        exported = yaml.safe_load(catalog_export.export_files(self.db)[f"{ITEM}.yaml"])
        self.assertEqual(exported["tech_stacks"], DOCUMENT["tech_stacks"])
        report = catalog_export.import_files(self.db, {f"{ITEM}.yaml": catalog_export.render(exported)})
        self.assertEqual((report["inserted"], report["updated"], report["conflicts"], report["kept_edits"]), ([], [], [], []))

    def test_an_item_without_bindings_exports_without_a_tech_stacks_key(self):
        catalog_export.import_files(self.db, files())
        with_bindings = {b.item_id for b in self.db.query(models.ItemTechStackBinding)}
        legacy = [yaml.safe_load(text) for name, text in catalog_export.export_files(self.db).items()
                  if name[:-5] not in with_bindings]
        self.assertTrue(legacy)
        self.assertTrue(all("tech_stacks" not in document for document in legacy))

    def test_a_reseed_keeps_an_edited_binding_and_reports_a_conflict_when_the_default_changed_too(self):
        catalog_export.import_files(self.db, files())
        binding = self.db.get(models.ItemTechStackBinding, (ITEM, "npm"))
        binding.engine_guidance = "Edited in the UI."
        self.db.flush()

        report = catalog_export.import_files(self.db, files())  # the default did not change: the edit stands
        self.assertIn("item_tech_stack_bindings react-sample-item / npm", report["kept_edits"])
        self.assertEqual(self.db.get(models.ItemTechStackBinding, (ITEM, "npm")).engine_guidance, "Edited in the UI.")

        changed = copy.deepcopy(DOCUMENT)
        changed["tech_stacks"]["npm"]["engine_guidance"] = "A new factory default."
        report = catalog_export.import_files(self.db, files(changed))  # both changed: left as is, reported
        self.assertEqual([c["row"] for c in report["conflicts"]], ["react-sample-item / npm"])
        self.assertEqual(self.db.get(models.ItemTechStackBinding, (ITEM, "npm")).engine_guidance, "Edited in the UI.")

    def test_an_unedited_variant_takes_a_new_default(self):
        catalog_export.import_files(self.db, files())
        changed = copy.deepcopy(DOCUMENT)
        changed["tech_stacks"]["npm"]["variants"][RESOLUTION]["target_description"] = "React 19"
        report = catalog_export.import_files(self.db, files(changed))
        self.assertIn("resolution_tech_stack_variants react-sample-item-modernize / npm", report["updated"])
        self.assertEqual(self.db.get(models.ResolutionTechStackVariant, (RESOLUTION, "npm")).target_description, "React 19")

    def test_a_block_naming_an_unregistered_signal_is_accepted_and_stays_not_ready_like_an_item(self):
        later = copy.deepcopy(DOCUMENT)
        later["tech_stacks"]["npm"]["detection"] = {"match": {"all": [{"id": "x", "signal": {"name": "NOT_A_SIGNAL_YET"}}],
                                                              "any": [], "atLeast": [], "none": [], "metadata": []}}
        later["tech_stacks"]["npm"]["signal_support"] = {}
        catalog_export.import_files(self.db, files(later))
        binding = self.db.get(models.ItemTechStackBinding, (ITEM, "npm"))
        self.assertEqual((binding is not None, binding.state), (True, "not_ready"))

    # ---------- readiness: support, then binding, then the item rollup ----------

    def states(self):
        item = self.db.get(models.CatalogItem, ITEM)
        binding = self.db.get(models.ItemTechStackBinding, (ITEM, "npm"))
        support = self.db.get(models.SignalTechStackSupport, ("REACT_VERSION", "npm"))
        return item.state, binding.state, support.state

    def test_while_the_extractor_is_planned_support_binding_and_item_are_all_not_ready(self):
        from app.items import readiness
        self.db.get(models.Extractor, "NpmProjectExtractor").status = "planned"
        readiness.refresh_readiness(self.db)
        catalog_export.import_files(self.db, files())
        self.assertEqual(self.states(), ("not_ready", "not_ready", "not_ready"))
        binding = self.db.get(models.ItemTechStackBinding, (ITEM, "npm"))
        self.assertEqual(binding.state_reason["blocking_signals"][0]["reason_code"], "extractor_not_implemented")
        self.assertEqual(self.db.get(models.CatalogItem, ITEM).state_reason["reason_code"], "no_tech_stack_ready")

    def test_shipping_the_extractor_makes_support_then_binding_then_the_item_ready(self):
        from app.items import readiness
        catalog_export.import_files(self.db, files())
        extractor = self.db.get(models.Extractor, "NpmProjectExtractor")
        extractor.status = "implemented"
        readiness.refresh_readiness(self.db)
        self.assertEqual(self.states(), ("ready", "ready", "ready"))

    def test_a_signal_the_stack_does_not_support_blocks_its_binding(self):
        from app.items import readiness
        later = copy.deepcopy(DOCUMENT)
        # DOCKERFILE_FILE is a registered signal, but no tech stack other than .NET declares support for it.
        later["tech_stacks"]["npm"]["detection"] = {"match": {"all": [{"id": "d", "signal": {"name": "DOCKERFILE_FILE"}}],
                                                              "any": [], "atLeast": [], "none": [], "metadata": []}}
        later["tech_stacks"]["npm"]["signal_support"] = {}
        catalog_export.import_files(self.db, files(later))
        self.db.get(models.Extractor, "NpmProjectExtractor").status = "implemented"
        readiness.refresh_readiness(self.db)
        binding = self.db.get(models.ItemTechStackBinding, (ITEM, "npm"))
        self.assertEqual((binding.state, binding.state_reason["blocking_signals"][0]["reason_code"]),
                         ("not_ready", "signal_not_supported"))
        self.assertEqual(self.db.get(models.CatalogItem, ITEM).state, "not_ready")

    def test_an_item_without_bindings_is_computed_exactly_as_before(self):
        from app.items import readiness
        legacy = [i for i in self.db.query(models.CatalogItem).filter(models.CatalogItem.state == "ready")][:5]
        self.assertTrue(legacy)
        before = [(i.id, i.state, i.state_reason) for i in legacy]
        readiness.refresh_readiness(self.db)
        for item in legacy:
            readiness.recompute_item(self.db, item)
        self.assertEqual([(i.id, i.state, i.state_reason) for i in legacy], before)

    def test_the_baseline_knows_the_three_tables(self):
        for model in (models.ItemTechStackBinding, models.ResolutionTechStackVariant, models.SignalTechStackSupport):
            self.assertIn(model, baseline.CONTENT_FIELDS)
            self.assertIn(model, baseline.TABLES)
            self.assertFalse(hasattr(model, "seeded_fields"), "the contract gives these tables a whole-row hash only")

    # ---------- signal support per tech stack (tech-stacks/<id>.yaml) ----------

    def test_every_support_row_is_exported_in_its_stack_file_even_one_no_item_reads(self):
        self.db.get(models.SignalTechStackSupport, ("REACT_ENZYME_IMPORT", "npm")).introduced_in_version = "9.9.9"
        # No item reads it any more: every npm binding (and its variants) gone.
        self.db.query(models.ResolutionTechStackVariant).filter_by(tech_stack_id="npm").delete()
        self.db.query(models.ItemTechStackBinding).filter_by(tech_stack_id="npm").delete()
        self.db.flush()
        stack = yaml.safe_load(catalog_export.support_files(self.db)["npm.yaml"])
        self.assertEqual(stack["tech_stack_id"], "npm")
        self.assertEqual(stack["signal_support"]["REACT_ENZYME_IMPORT"],
                         {"extractor_name": "ReactCodeExtractor", "introduced_in_version": "9.9.9"})
        # No item exports it, so only the stack file keeps it.
        self.assertNotIn("9.9.9", "".join(catalog_export.export_files(self.db).values()))

    def test_an_import_takes_the_stack_file_over_an_item_copy(self):
        self.db.query(models.SignalTechStackSupport).filter_by(tech_stack_id="npm").delete()
        self.db.flush()
        stack = catalog_export.render({"tech_stack_id": "npm", "signal_support": {
            "REACT_VERSION": {"extractor_name": "NpmProjectExtractor", "introduced_in_version": "2.0.0"}}})
        catalog_export.import_files(self.db, files(), {"npm.yaml": stack})
        self.assertEqual(self.db.get(models.SignalTechStackSupport, ("REACT_VERSION", "npm")).introduced_in_version, "2.0.0")

    def test_two_items_whose_copies_disagree_are_reported_and_the_first_is_kept(self):
        self.db.query(models.SignalTechStackSupport).filter_by(tech_stack_id="npm").delete()
        self.db.flush()
        other = copy.deepcopy(DOCUMENT)
        other["id"] = "zz-" + ITEM
        other["resolutions"][0]["id"] = "zz-" + RESOLUTION
        other["tech_stacks"]["npm"]["variants"] = {"zz-" + RESOLUTION: DOCUMENT["tech_stacks"]["npm"]["variants"][RESOLUTION]}
        other["tech_stacks"]["npm"]["signal_support"]["REACT_VERSION"]["introduced_in_version"] = "3.0.0"
        report = catalog_export.import_files(self.db, {**files(), **files(other)})
        self.assertEqual(self.db.get(models.SignalTechStackSupport, ("REACT_VERSION", "npm")).introduced_in_version, "1.0.0")
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("zz-" + ITEM, report["warnings"][0])

    def test_a_stack_file_with_the_wrong_name_is_refused(self):
        stack = catalog_export.render({"tech_stack_id": "npm", "signal_support": {}})
        with self.assertRaises(ValueError):
            catalog_export.import_files(self.db, files(), {"other.yaml": stack})


if __name__ == "__main__":
    unittest.main()
