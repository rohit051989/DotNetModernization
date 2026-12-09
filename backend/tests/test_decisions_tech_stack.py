"""Engagement decisions per tech stack (docs/DATA-MODEL-MULTI-TECH-STACK.html, section 6): a decision with no tech stack
covers every stack the item is bound to, which is every decision there was; one with a tech stack covers that stack only,
needs the item's binding for it, and can be approved only with a resolution that has a variant for it.

Route handlers are plain functions called with a session in one rolled-back transaction (tests/test_item_catalog.py).
"""
import datetime
import unittest

from fastapi import HTTPException, Response
from sqlalchemy.orm import Session

from app import models
from app.db import engine
from app.items import schemas as s
from app.items import tech_stack_schemas as t
from app.routers import catalog_items, catalog_tech_stacks as stacks, item_decisions
from tests.support import TEST_ENGAGEMENT_ID, ensure_test_engagement

ITEM = "react-decision-sample"
A, B = "react-decision-sample-a", "react-decision-sample-b"
DETECTION = {"match": {"all": [{"id": "v", "signal": {"name": "REACT_VERSION"}}]}}
APPROVED = dict(status="approved", rationale="because", approver_name="An Approver", decision_date=datetime.date(2026, 12, 2))


class DecisionsPerStack(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.outer = self.connection.begin()
        self.db = Session(bind=self.connection, join_transaction_mode="create_savepoint")
        ensure_test_engagement(self.db)
        catalog_items.create_item(s.CatalogItemCreate(
            id=ITEM, name="Decision sample", scope="application", category="framework", detection=DETECTION), db=self.db)
        for rid, default in ((A, True), (B, False)):
            catalog_items.create_resolution(ITEM, s.ResolutionCreate(
                id=rid, name=rid, consumer_impact="low", effort="low", is_default=default), db=self.db)

    def tearDown(self):
        self.db.close()
        self.outer.rollback()
        self.connection.close()

    def bind(self, stack):
        item = self.db.get(models.CatalogItem, ITEM)
        stacks.put_binding(ITEM, stack, t.BindingWrite(detection=DETECTION), db=self.db,
                           if_match=str(self.binding_version(stack)))
        self.db.refresh(item)

    def binding_version(self, stack):
        binding = self.db.get(models.ItemTechStackBinding, (ITEM, stack))
        return binding.edit_version if binding else 0

    def variant(self, resolution, stack, **fields):
        item = self.db.get(models.CatalogItem, ITEM)
        self.db.refresh(item)
        stacks.put_variant(ITEM, stack, resolution, t.VariantWrite(**fields), db=self.db, if_match=str(item.edit_version))

    def decide(self, stack="unset", **fields):
        payload = s.EngagementDecisionUpsert(**({"tech_stack_id": stack} if stack != "unset" else {}), **fields)
        return item_decisions.upsert_item_decision(
            TEST_ENGAGEMENT_ID, ITEM, payload, Response(), db=self.db, if_match=str(self.decision_version(stack)))

    def decision_version(self, stack):
        found = item_decisions._live_decision(self.db, TEST_ENGAGEMENT_ID, ITEM, tech_stack_id=None if stack == "unset" else stack)
        return found.version if found else 0

    def assert_http(self, expected_status, code, fn, *args, **kwargs):
        # Not named `status`: a decision's own `status` keyword (APPROVED) is passed through kwargs.
        with self.assertRaises(HTTPException) as ctx:
            fn(*args, **kwargs)
        self.assertEqual(ctx.exception.status_code, expected_status)
        self.assertIn(code, [d.get("code") for d in ctx.exception.detail], ctx.exception.detail)

    # ---- the decision that has no tech stack is the decision there always was ----

    def test_a_decision_with_no_tech_stack_is_unchanged_and_reports_none(self):
        decided = self.decide(resolution_id=A, **APPROVED)
        self.assertEqual((decided.tech_stack_id, decided.status), (None, "approved"))
        found = item_decisions.get_item_decision(TEST_ENGAGEMENT_ID, ITEM, db=self.db, tech_stack=None)
        self.assertEqual(found.id, decided.id)

    # ---- a decision for one tech stack ----

    def test_a_stack_decision_needs_the_items_binding_for_that_stack(self):
        self.assert_http(422, "NO_BINDING_FOR_TECH_STACK", self.decide, "npm", resolution_id=A)

    def test_an_unknown_tech_stack_is_not_found(self):
        self.assert_http(404, "NOT_FOUND", self.decide, "cobol", resolution_id=A)

    def test_approval_needs_a_variant_of_the_chosen_resolution_for_the_stack(self):
        self.bind("npm")
        self.variant(A, "npm", is_default=True)
        self.assert_http(422, "RESOLUTION_NOT_OFFERED_FOR_TECH_STACK", self.decide, "npm", resolution_id=B, **APPROVED)
        decided = self.decide("npm", resolution_id=A, **APPROVED)
        self.assertEqual((decided.tech_stack_id, decided.status), ("npm", "approved"))

    def test_a_pending_stack_decision_may_name_a_resolution_with_no_variant_yet(self):
        self.bind("npm")
        self.variant(A, "npm", is_default=True)
        self.assertEqual(self.decide("npm", resolution_id=B).status, "pending")

    # ---- the scope names the decision ----

    def test_two_stacks_have_two_live_decisions_and_each_is_updated_in_place(self):
        for stack in ("npm", "dotnet"):
            self.bind(stack)
            self.variant(A, stack, is_default=True)
        first = self.decide("npm", resolution_id=A)
        other = self.decide("dotnet", resolution_id=A)
        self.assertNotEqual(first.id, other.id)
        again = self.decide("npm", rationale="changed")
        self.assertEqual((again.id, again.rationale, again.version), (first.id, "changed", 2))
        self.assertEqual(item_decisions.get_item_decision(TEST_ENGAGEMENT_ID, ITEM, db=self.db, tech_stack="dotnet").id, other.id)

    def test_a_decision_for_every_stack_and_one_for_a_single_stack_cannot_both_be_live(self):
        self.bind("npm")
        self.variant(A, "npm", is_default=True)
        self.decide(resolution_id=A)  # every stack
        self.assert_http(409, "DECISION_SCOPE_CONFLICT", self.decide, "npm", resolution_id=A)

    def test_and_the_other_way_round(self):
        self.bind("npm")
        self.variant(A, "npm", is_default=True)
        self.decide("npm", resolution_id=A)
        self.assert_http(409, "DECISION_SCOPE_CONFLICT", self.decide, resolution_id=A)

    def test_superseding_the_stack_decision_lets_a_decision_for_every_stack_stand(self):
        self.bind("npm")
        self.variant(A, "npm", is_default=True)
        stack_decision = self.decide("npm", resolution_id=A)
        item_decisions.supersede_item_decision(stack_decision.id, db=self.db, if_match=str(stack_decision.version))
        self.assertIsNone(self.decide(resolution_id=A).tech_stack_id)

    # ---- a decision for every stack covers every stack the item is bound to ----

    def test_approving_for_every_stack_needs_a_variant_for_each_stack_the_item_is_bound_to(self):
        for stack in ("npm", "dotnet"):
            self.bind(stack)
        self.variant(A, "npm", is_default=True)  # no variant for dotnet
        self.assert_http(422, "RESOLUTION_NOT_OFFERED_FOR_TECH_STACK", self.decide, resolution_id=A, **APPROVED)
        self.variant(A, "dotnet", is_default=True)
        self.assertEqual(self.decide(resolution_id=A, **APPROVED).status, "approved")


if __name__ == "__main__":
    unittest.main()
