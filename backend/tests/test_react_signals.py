"""The npm tech stack's signals and the React items (docs/DATA-MODEL-MULTI-TECH-STACK.html, section 5).

The two npm extractors are implemented: the fingerprinting step's dispatcher runs them when the npm stack is switched
on. The one rule that matters: no React item may be ready while it has no npm binding, because a ready legacy item without
bindings runs on every .NET project and reports checked_absent on code it cannot have (app.techstacks.applicability).
Every React item therefore has an npm binding in catalog/items. Runs in this test run's own schema (tests/__init__.py).
"""
import unittest

from sqlalchemy.orm import Session

from app import models
from app.db import engine
from app.items.detection import referenced_signal_names

REACT_CODE = {"REACT_CLASS_COMPONENT", "REACT_ENZYME_IMPORT", "REACT_LEGACY_LIFECYCLE", "REACT_REDUX_CREATE_STORE"}
NPM_PROJECT = {"REACT_CRA_SCRIPTS", "REACT_JAVASCRIPT_PROJECT", "REACT_LINUX_DEPLOYMENT", "REACT_NODE_ENGINE", "REACT_NPM_PACKAGE_DEPRECATED",
               "REACT_PACKAGE_MANAGER", "REACT_SPA_IIS_HOSTING", "REACT_VERSION"}
REACT_ITEMS = {"react-class-components", "react-cra-to-vite", "react-deprecated-npm-packages", "react-enzyme-tests",
               "react-javascript-to-typescript", "react-legacy-redux", "react-linux-deployment-config", "react-spa-on-iis-host", "react-version-upgrade"}


class ReactSignals(unittest.TestCase):
    def setUp(self):
        self.db = Session(bind=engine)
        self.addCleanup(self.db.close)

    def test_the_two_npm_extractors_are_implemented_and_tagged_npm(self):
        rows = {e.name: e for e in self.db.query(models.Extractor).filter_by(tech_stack_id="npm")}
        self.assertEqual(sorted(rows), ["NpmProjectExtractor", "ReactCodeExtractor"])
        self.assertEqual({e.status for e in rows.values()}, {"implemented"})
        self.assertEqual(set(rows["ReactCodeExtractor"].emits), REACT_CODE)
        self.assertEqual(set(rows["NpmProjectExtractor"].emits), NPM_PROJECT)

    def test_dotnet_extractors_are_not_tagged(self):
        tagged = [e.name for e in self.db.query(models.Extractor).filter(models.Extractor.tech_stack_id.isnot(None))]
        self.assertEqual(sorted(tagged), ["NpmProjectExtractor", "ReactCodeExtractor"])

    def test_every_react_signal_is_registered_and_ready(self):
        signals = {s.name: s for s in self.db.query(models.SignalRegistryEntry).filter(
            models.SignalRegistryEntry.name.like("REACT\\_%", escape="\\"))}
        self.assertEqual(set(signals), REACT_CODE | NPM_PROJECT)
        for name, signal in signals.items():
            self.assertEqual(signal.state, "ready", name)

    def test_every_react_item_has_a_live_npm_binding_and_is_ready(self):
        items = {i.id: i for i in self.db.query(models.CatalogItem).filter(models.CatalogItem.id.like("react-%"))}
        self.assertEqual(set(items), REACT_ITEMS)
        bindings = {b.item_id: b for b in self.db.query(models.ItemTechStackBinding).filter_by(tech_stack_id="npm")
                    .filter(models.ItemTechStackBinding.deleted_at.is_(None))}
        self.assertEqual(set(bindings), REACT_ITEMS)
        for item_id in REACT_ITEMS:
            self.assertEqual((items[item_id].state, bindings[item_id].state), ("ready", "ready"), item_id)

    def test_every_react_item_has_a_default_variant_and_support_for_each_signal_it_reads(self):
        for item_id in sorted(REACT_ITEMS):
            binding = self.db.get(models.ItemTechStackBinding, (item_id, "npm"))
            defaults = self.db.query(models.ResolutionTechStackVariant).filter_by(
                item_id=item_id, tech_stack_id="npm", is_default=True).filter(
                models.ResolutionTechStackVariant.deleted_at.is_(None)).count()
            self.assertEqual(defaults, 1, item_id)
            supported = {s.signal_name for s in self.db.query(models.SignalTechStackSupport).filter_by(tech_stack_id="npm")}
            self.assertLessEqual(referenced_signal_names(binding.detection), supported, item_id)

    def test_no_item_that_needs_only_npm_signals_is_ready_without_an_npm_binding(self):
        npm_signals = {s.name for s in self.db.query(models.SignalRegistryEntry).filter(
            models.SignalRegistryEntry.expected_extractor.in_(
                [e.name for e in self.db.query(models.Extractor).filter_by(tech_stack_id="npm")]))}
        bound = {b.item_id for b in self.db.query(models.ItemTechStackBinding).filter(
            models.ItemTechStackBinding.deleted_at.is_(None))}
        unbound = []
        for item in self.db.query(models.CatalogItem).filter_by(state="ready"):
            needed = referenced_signal_names(item.detection)
            if needed and needed <= npm_signals and item.id not in bound:
                unbound.append(item.id)
        self.assertEqual(unbound, [], "an item that needs only npm signals must have an npm binding before it is ready")


if __name__ == "__main__":
    unittest.main()
