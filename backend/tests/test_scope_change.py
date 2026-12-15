"""A scope change prepares a new conversion with a short job; a rescan stays as it is (36-COPILOT-ENHANCED-CONVERSION.md
Part O "A scope change"; app.scope.change).

A two-project repository (App and Lib, neither referencing the other) is generated into a scratch folder, committed,
registered to a developer on a simulated machine, and discovered by the real job in this test run's own schema
(tests/__init__.py), which prepares conversion 1. Rescans and saves go through the API as a server would call it
(tests.asgi_client), through the real guard and policy; their jobs are the real ones, run before the call returns.
Only `dotnet build`/`dotnet test`, the advisory check and sibling detection are stood in for. The tests run in order.

- a rescan runs the full discovery job and keeps the conversion number (an unrun conversion refreshed in place);
- a scope change on an unrun conversion, and on a run one, each prepares the next number with only the short job's one
  step run (conversion-preparation), no discovery; the previous conversion is marked superseded, by whom and when, and
  left intact (its branch, worktree, commits and scope); the new one's stages start at waiting, and its record, its
  last-prepare.json and the Activity tab record the scope change; the Conversion tab counts the superseded ones and
  those never run;
- saving a scope identical to the current one saves and creates nothing;
- a repository that moved since discovery, and one whose last scan failed, refuse the save with the offer of a rescan,
  saving nothing; after the rescan the same save prepares the next conversion.

Uses stdlib unittest. About three minutes: three discovery runs.
"""
import contextlib
import datetime
import json
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from sqlalchemy import text

from app import models
from app.auth import machine, service
from app.config import settings
from app.conversion import dotnet
from app.db import SessionLocal
from app.deletion import service as deletion
from app.engine import convert, siblings, stages
from app.main import app
from app.repositories import service as repositories_service
from app.repositories.schemas import RegisterLocalPathRequest
from app.scope import change
from app.steps.conversion_preparation import LAST_PREPARE
from app.toolchain import service as toolchain
from app.workflow.runtime import service as runtime
from tests.asgi_client import Client
from tests.tiers import slow

ENGAGEMENT = "t-engagement-scope-change"
PASSWORD = "a-long-enough-password"
SDK = '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n    <TargetFramework>net8.0</TargetFramework>\n  </PropertyGroup>\n</Project>\n'
FILES = {
    "App/App.csproj": SDK,
    "App/Clock.cs": "namespace App;\npublic class Clock { public System.DateTime Now() => System.DateTime.Now; }\n",
    "Lib/Lib.csproj": SDK,
    "Lib/Thing.cs": "namespace Lib;\npublic class Thing { public System.DateTime At() => System.DateTime.Now; }\n",
}
APP, LIB = "App/App.csproj", "Lib/Lib.csproj"
DISCOVERY = "phase0-repository-discovery"


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=Dev", "-c", "user.email=dev@client-a.example", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@contextlib.contextmanager
def on(host: str, account: str):
    with mock.patch.object(machine, "hostname", return_value=host), \
            mock.patch.object(machine, "windows_account", return_value=account):
        yield


def stood_in():
    """What is stood in for while the jobs run: green builds and tests, no advisories, no sibling folders, no public
    feed. Everything else, discovery's programs included, is real."""
    def build(tree, solution, timeout=1800):
        return dotnet.Run(True, 0, "stood in")

    def run_tests(tree, project, trx, timeout=1800, filter=None):
        trx.parent.mkdir(parents=True, exist_ok=True)
        trx.write_text("<TestRun />\n", encoding="utf-8")
        return dotnet.Run(True, 0, "stood in"), dotnet.TestResults(total=1, passed=1, passed_tests=[f"{project}:Adds"])

    return [mock.patch.object(dotnet, "build", side_effect=build), mock.patch.object(dotnet, "test", side_effect=run_tests),
            mock.patch.object(dotnet, "shutdown_build_servers"), mock.patch.object(toolchain, "blocking", return_value=None),
            mock.patch.object(convert, "check_advisories", return_value=[]),
            mock.patch.object(siblings, "detect", return_value=[]),
            mock.patch.object(settings, "compare_public_nuget_feed", False)]


@slow
class ScopeChangePreparesANewConversion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patches = stood_in()
        for p in cls.patches:
            p.start()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name).resolve() / "TwoProjects"
        for rel, body in FILES.items():
            (cls.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (cls.root / rel).write_text(body, encoding="utf-8")
        git(cls.root, "init", "-q", "-b", "main")
        git(cls.root, "add", "-A")
        git(cls.root, "commit", "-qm", "base")

        tag = uuid.uuid4().hex[:6]
        cls.ann = (rf"CORP\ann{tag}", f"HOST-A-{tag}", f"ann-{tag}")
        cls.db = SessionLocal()
        cls.user_id = service.create_user(cls.db, login=cls.ann[2], name="Ann", windows_account=cls.ann[0], role="developer",
                                          host_names=[cls.ann[1]], password=PASSWORD, must_change_password=False).id
        cls.db.add(models.Engagement(id=ENGAGEMENT, client_name="Test engagement (scope change)",
                                     target_platform="Linux / OpenShift Container Platform 4", default_posture="lift-and-shift"))
        cls.db.commit()
        cls.repo = repositories_service.register_local_path(
            cls.db, cls.db.get(models.Engagement, ENGAGEMENT), RegisterLocalPathRequest(source_type="local_path", local_path=str(cls.root)))
        cls.repo.owner_user_id, cls.repo.registered_host = cls.user_id, cls.ann[1]
        cls.db.commit()
        cls.slug = cls.repo.slug
        # The first discovery, as registering starts it: it ends by preparing conversion 1.
        token = repositories_service.start_rescan(cls.repo)
        cls.db.commit()
        first = runtime.launch_job(cls.db, DISCOVERY, {"engagement_id": ENGAGEMENT, "repository_id": str(cls.repo.id),
                                                       "ingest_token": token}, triggered_by="manual")
        cls.db.commit()
        assert first.batch_status == "COMPLETED", first.exit_message
        cls.url = f"/api/repositories/{cls.repo.id}"

    @classmethod
    def tearDownClass(cls):
        cls.db.rollback()
        engagement = cls.db.get(models.Engagement, ENGAGEMENT)
        if engagement is not None:
            deletion.delete(cls.db, deletion.engagement_plan(cls.db, engagement), engagement.client_name, via="test")
        cls.db.execute(text("update activity_records set user_id = null where user_id = :u"), {"u": cls.user_id})
        cls.db.execute(text("delete from users where id = :u"), {"u": cls.user_id})
        cls.db.commit()
        cls.db.close()
        for p in cls.patches:
            p.stop()
        cls.tmp.cleanup()

    # ---------- helpers

    def call(self, method: str, path: str, body=None, version=None):
        client = Client(app)
        with on(self.ann[1], self.ann[0]):
            signed = client.post("/api/auth/sign-in", {"login": self.ann[2], "password": PASSWORD})
            self.assertEqual(signed.status, 200, signed.body)
            return client.request(method, self.url + path, body,
                                  headers={"If-Match": str(version)} if version is not None else None)

    def save(self, excluded: list[str], version: int):
        return self.call("PUT", "/scope", {"excluded": excluded, "reason": "pilot: App first"}, version)

    def executions(self, job: str) -> list:
        self.db.expire_all()
        return runtime.list_executions(self.db, job_name=job, repository_id=str(self.repo.id), limit=100)

    def steps_of(self, execution_id) -> list[str]:
        return [s.step_name for s in runtime.get_step_executions(self.db, execution_id)]

    def records(self) -> dict[int, dict]:
        return {r["number"]: r for r in convert.records(ENGAGEMENT, self.slug)}

    def last_prepare(self) -> dict:
        return json.loads((convert.conversions_dir(ENGAGEMENT, self.slug) / LAST_PREPARE).read_text(encoding="utf-8"))

    def assert_short_job(self, answer, number: int, previous: int, discoveries_before: int):
        """The save prepared conversion `number` with the short job alone, superseding `previous`, left intact."""
        self.assertEqual(answer.status, 200, answer.body)
        saved = answer.json()
        self.assertEqual((saved["conversion"], saved["supersedes"], saved["unchanged"]), (number, previous, False))
        execution = self.db.get(models.WfJobExecution, uuid.UUID(saved["prepare_job_execution_id"]))
        self.db.refresh(execution)
        self.assertEqual(execution.batch_status, "COMPLETED", execution.exit_message)
        self.assertEqual(self.db.get(models.WfJobInstance, execution.job_instance_id).job_name, change.JOB)
        self.assertEqual(self.steps_of(execution.id), ["conversion-preparation"])     # only the step that reads the scope
        self.assertEqual(len(self.executions(DISCOVERY)), discoveries_before)       # no discovery run
        records = self.records()
        self.assertEqual(max(records), number)
        new, old = records[number], records[previous]
        self.assertEqual(new["branch"], f"conversion/{number}")
        self.assertNotEqual(new["worktree"], old["worktree"])
        self.assertEqual(new["scopeChange"]["supersedes"], previous)
        self.assertEqual(new["scopeChange"]["version"], saved["version"])
        self.assertEqual(new["scopeChange"]["by"], f"Ann ({self.ann[2]})")
        self.assertEqual(new["scopeChange"]["on"], self.ann[1])
        self.assertEqual(old["supersededBy"]["number"], number)
        self.assertEqual(old["supersededBy"]["by"], f"Ann ({self.ann[2]})")
        self.assertEqual(old["supersededBy"]["reason"], "scope changed")
        self.assertTrue(Path(old["worktree"]).is_dir())                             # left intact
        self.assertEqual(git(Path(old["worktree"]), "rev-parse", "--abbrev-ref", "HEAD"), old["branch"])
        attempt = self.last_prepare()
        self.assertEqual((attempt["status"], attempt["number"]), ("prepared", number))
        self.assertEqual(attempt["scopeChange"]["version"], saved["version"])
        self.assertIn(f"conversion {previous} superseded", attempt["message"])
        repo = self.db.get(models.Repository, self.repo.id)
        listed = stages.listing(self.db, repo, number, [stages.REVIEW, stages.CONVERSION])
        self.assertEqual({s["status"] for s in listed}, {stages.WAITING})
        recorded = [r.summary for r in self.db.query(models.ActivityRecord).filter_by(
            subject_type="conversion_scope", subject_id=str(self.repo.id), action="prepare conversion after scope change")]
        self.assertTrue(any(s.startswith(f"conversion {number} prepared with scope version {saved['version']}") and
                            f"conversion {previous} kept, superseded by it" in s for s in recorded), recorded)
        return new, old

    # ---------- the tests, in order

    def test_1_a_rescan_runs_the_full_job_and_keeps_the_conversion_number(self):
        self.assertEqual(sorted(self.records()), [1])
        before = self.records()[1]
        answer = self.call("POST", "/rescan")
        self.assertEqual(answer.status, 202, answer.body)
        execution = self.db.get(models.WfJobExecution, uuid.UUID(str(answer.json()["job_execution_id"])))
        self.db.refresh(execution)
        self.assertEqual(execution.batch_status, "COMPLETED", execution.exit_message)
        ran = self.steps_of(execution.id)
        for step in ("repository-ingest", "solution-discovery", "item-detection", "impact-analysis",
                     "risk-scoring-tier-assignment", "conversion-preparation"):
            self.assertIn(step, ran)
        self.assertEqual(sorted(self.records()), [1])                               # the same number, refreshed
        self.assertEqual(self.last_prepare()["status"], "refreshed")
        self.assertNotEqual(self.records()[1]["preparedAt"], before["preparedAt"])
        self.assertIsNone(self.records()[1].get("supersededBy"))

    def test_2_a_scope_change_on_an_unrun_conversion_prepares_the_next_with_only_the_short_job(self):
        scope = self.call("GET", "/scope").json()
        self.assertEqual((scope["on_save"]["prepares"], scope["on_save"]["supersedes"], scope["on_save"]["refused"]),
                         (2, 1, None))
        one = self.records()[1]
        one_head = git(Path(one["worktree"]), "rev-parse", "HEAD")
        new, old = self.assert_short_job(self.save([LIB], 0), 2, 1, len(self.executions(DISCOVERY)))
        self.assertEqual(new["scope"]["excluded"], [LIB])
        self.assertEqual(old["scope"]["excluded"], [])                              # its own scope, unchanged
        self.assertEqual(git(Path(old["worktree"]), "rev-parse", "HEAD"), one_head)
        saved = [r.summary for r in self.db.query(models.ActivityRecord).filter_by(
            subject_type="conversion_scope", subject_id=str(self.repo.id), action="save conversion scope")]
        self.assertTrue(any("conversion 2 to be prepared, superseding conversion 1" in s for s in saved), saved)
        tab = self.call("GET", "/conversions").json()
        self.assertEqual([c["number"] for c in tab["conversions"]], [2, 1])
        self.assertEqual(tab["superseded"], {"count": 1, "never_run": 1})
        self.assertEqual(tab["conversions"][1]["superseded_by"]["number"], 2)
        self.assertEqual(tab["conversions"][0]["scope_change"]["supersedes"], 1)
        self.assertEqual(tab["preparation_job"]["batch_status"], "COMPLETED")

    def test_3_a_scope_change_on_a_run_conversion_prepares_the_next_and_keeps_its_work(self):
        two = self.records()[2]
        wt = Path(two["worktree"])
        (wt / "App" / "Converted.cs").write_text("namespace App;\npublic class Converted { }\n", encoding="utf-8")
        git(wt, "add", "-A")
        git(wt, "commit", "-qm", "convert")
        converted = git(wt, "rev-parse", "HEAD")
        self.assertEqual(convert.status(two)["state"], "run")
        new, old = self.assert_short_job(self.save([], 1), 3, 2, len(self.executions(DISCOVERY)))
        self.assertEqual(new["scope"]["excluded"], [])
        self.assertEqual(git(wt, "rev-parse", "HEAD"), converted)                   # its work kept
        self.assertEqual(convert.status(old)["state"], "run")
        tab = self.call("GET", "/conversions").json()
        self.assertEqual(tab["superseded"], {"count": 2, "never_run": 1})

    def test_4_saving_the_same_scope_creates_nothing(self):
        jobs = len(self.executions(change.JOB))
        answer = self.save([], 2)
        self.assertEqual(answer.status, 200, answer.body)
        saved = answer.json()
        self.assertEqual((saved["unchanged"], saved["version"], saved["conversion"], saved["prepare_job_execution_id"]),
                         (True, 2, None, None))
        self.assertEqual(len(self.executions(change.JOB)), jobs)
        self.assertEqual(max(self.records()), 3)
        self.assertEqual(self.call("GET", "/scope").json()["version"], 2)

    def test_5_a_repository_moved_since_discovery_refuses_with_the_offer_of_a_rescan(self):
        (self.root / "App" / "Later.cs").write_text("namespace App;\npublic class Later { }\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "later")
        try:
            refused = self.call("GET", "/scope").json()["on_save"]["refused"]
            self.assertIn("moved since discovery scanned it", refused)
            answer = self.save([LIB], 2)
            self.assertEqual((answer.status, answer.code), (409, change.REFUSED), answer.body)
            self.assertIn("moved since discovery scanned it", answer.message)
            self.assertIn("Rescan the repository", answer.message)
            self.assertEqual(self.call("GET", "/scope").json()["version"], 2)       # nothing saved
            self.assertEqual(max(self.records()), 3)
        finally:
            git(self.root, "reset", "-q", "--hard", "HEAD~1")

    def test_6_a_failed_last_scan_refuses_until_a_rescan_then_the_save_prepares_the_next(self):
        # A real failed scan: discovery of a checkout that is not there fails at repository-ingest.
        away = self.root.with_name("TwoProjects-away")
        self.root.rename(away)
        try:
            repo = self.db.get(models.Repository, self.repo.id)
            token = repositories_service.start_rescan(repo)
            self.db.commit()
            failed = runtime.launch_job(self.db, DISCOVERY, {"engagement_id": ENGAGEMENT, "repository_id": str(repo.id),
                                                             "ingest_token": token}, triggered_by="manual")
            self.db.commit()
            self.assertEqual(failed.batch_status, "FAILED")
        finally:
            away.rename(self.root)
        answer = self.save([LIB], 2)
        self.assertEqual((answer.status, answer.code), (409, change.REFUSED), answer.body)
        self.assertIn("failed at repository-ingest", answer.message)
        self.assertIn("Rescan the repository", answer.message)
        self.assertEqual(self.call("GET", "/scope").json()["version"], 2)
        # The rescan the refusal offers: the full job, conversion 3 (not run) refreshed, keeping its number.
        rescan = self.call("POST", "/rescan")
        self.assertEqual(rescan.status, 202, rescan.body)
        self.assertEqual(max(self.records()), 3)
        self.assertEqual(self.last_prepare()["status"], "refreshed")
        self.assert_short_job(self.save([LIB], 2), 4, 3, len(self.executions(DISCOVERY)))


class VerifyingASupersededConversion(unittest.TestCase):
    """Found by the 170-project scope test: after a scope change, two conversions start from one commit with different
    scopes, and verifying the earlier one measured its baseline with the later one's plan (other test projects). The
    verifier now uses only the verified conversion's own plan (its record's planId); a record without one keeps the
    earlier rule. Quick: a rolled-back session, no job."""

    def setUp(self):
        from tests.test_item_catalog import ItemCatalogTestCase

        self.case = ItemCatalogTestCase()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.db = self.case.db
        from tests.support import TEST_ENGAGEMENT_ID, ensure_test_engagement

        ensure_test_engagement(self.db)
        tag = uuid.uuid4().hex[:8]
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"t-{tag}", root_folder_name=f"t-{tag}",
                                      slug=f"t-{tag}", local_path=f"C:/nowhere/t-{tag}", local_path_normalised=f"c:/nowhere/t-{tag}",
                                      source_type="local_path", ingest_status="scanned")
        self.db.add(self.repo)
        self.db.flush()
        self.tmp = Path(tempfile.mkdtemp(prefix="superseded-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.plans = {}
        # Conversion 2's plan measured App and its tests; conversion 3's, made later after a scope change, App only.
        for number, tests in ((2, {"Tests/AppTests.csproj": 4, "Tests/LibTests.csproj": 3}), (3, {"Tests/AppTests.csproj": 4})):
            plan = models.ConversionPlan(
                id=uuid.uuid4(), repository_id=self.repo.id, engagement_id=TEST_ENGAGEMENT_ID, legacy_commit="b" * 40,
                target_layout="in_place", target_framework="net10.0", recipes=[], branch=f"conversion/{number}",
                worktree_path=str(self.tmp / str(number) / "wt"),
                created_at=datetime.datetime(2026, 12, 16, 9, number, tzinfo=datetime.timezone.utc),
                baseline={"passed": True, "commit": "b" * 40, "at": "2026-12-16T09:00:00+00:00", "evidence": [],
                          "tests": {p: {"total": n, "failed": 0, "skipped": 0} for p, n in tests.items()},
                          "total": sum(tests.values())})
            self.db.add(plan)
            self.plans[number] = str(plan.id)
        self.db.flush()

    def measured(self, **kwargs) -> dict:
        from app.engine import verifier

        return verifier.measured_baseline(self.db, self.repo, "b" * 40, None, self.tmp / str(uuid.uuid4()), **kwargs)[1]

    def test_the_verified_conversions_own_plan_is_its_baseline(self):
        own = self.measured(own_plan=self.plans[2])
        self.assertEqual((own["plan"], own["projects"], own["total"]),
                         (self.plans[2], ["Tests/AppTests.csproj", "Tests/LibTests.csproj"], 7))
        self.assertEqual(self.measured(own_plan=self.plans[3])["plan"], self.plans[3])

    def test_a_conversion_without_a_plan_never_borrows_another_conversions(self):
        self.assertIsNone(self.measured(own_plan=None)["plan"])

    def test_a_record_from_before_plans_were_recorded_keeps_the_newest_plan(self):
        self.assertEqual(self.measured()["plan"], self.plans[3])

    def test_convert_verify_passes_the_records_plan(self):
        from app.engine import verifier

        seen = {}
        records = [{"number": 2, "branch": "conversion/2", "baseline": "b" * 40, "planId": self.plans[2], "scope": {}},
                   {"number": 3, "branch": "conversion/3", "baseline": "b" * 40, "planId": self.plans[3], "scope": {}},
                   {"number": 1, "branch": "conversion/1", "baseline": "b" * 40, "scope": {}}]
        with mock.patch.object(convert, "records", return_value=records), \
                mock.patch.object(verifier, "verify", side_effect=lambda db, **k: seen.update(k["config"]) or {}):
            convert.verify(self.db, "e", "r", "conversion/2")
            self.assertEqual(seen["own_plan"], self.plans[2])
            seen.clear()
            convert.verify(self.db, "e", "r", "conversion/1")
            self.assertNotIn("own_plan", seen)
