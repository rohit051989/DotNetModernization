"""The conversion scope (36-COPILOT-ENHANCED-CONVERSION.md Part O; app.scope) on the synthetic 170-project repository,
with its four solutions sharing projects and a test project in none (tests/fixtures/synthetic_repository.py,
`solutions`), and a test class in each test project (`test_classes`).

The repository is generated into a scratch folder, committed, registered to a developer on a simulated machine, and
discovered by the real job in this test run's own schema (tests/__init__.py). Saves go through the API as a server
would call it (tests.asgi_client), through the real guard and policy. Preparation is the real one, package step
included, with the advisory check, sibling detection and `dotnet build`/`dotnet test` stood in for (each build records
the projects the solution it was asked for lists); the conversion's own solution is also read by the real MSBuild when
dotnet is installed. The verifier's builds, tests and re-discovery are stood in for, its rules are the real ones. The
tests run in order: each builds on the scope the one before saved.

- a repository nobody has scoped converts everything, as before;
- Save is refused while a kept project's dependency is excluded, with every problem listed together, and accepted once
  fixed; Deselect all is refused; a non-owner's save and a save from a stale copy are refused;
- the work list marks the excluded findings and counts them, and deletes none;
- preparation writes the OUT-OF-SCOPE.md notes (never over a file already there) and one solution of exactly the
  kept projects, spread across several solutions and one in none; the package step runs, building it at the baseline
  and on the branch and testing every kept unit test project; the instructions leave the excluded projects out;
- saving a changed scope prepares the next conversion with the short job's one step (conversion-rescope), whether the
  current one was run or not; the current one keeps its scope, marked superseded;
- the verifier builds and tests that solution, at the base commit and on the branch, and the excluded projects'
  tests and findings are not counted;
- a rescan keeps the scope, flags a new project, and drops an excluded project that is gone.

Uses stdlib unittest, same rationale as test_repository_ingest.py. About five minutes: two discovery runs.
"""
import contextlib
import json
import os
import re
import shutil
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
from app.conversion import dotnet, gitops, planner
from app.db import SessionLocal
from app.deletion import service as deletion
from app.engine import convert, siblings
from app.main import app
from app.repositories import service as repositories_service
from app.repositories.schemas import RegisterLocalPathRequest
from app.results import store
from app.scope import service as scope
from app.toolchain import service as toolchain
from app.workflow.runtime import service as runtime
from tests.asgi_client import Client
from tests.fixtures import synthetic_repository as synth
from tests.limits import time_limit
from tests.tiers import slow

ENGAGEMENT = "t-engagement-scope"
PASSWORD = "a-long-enough-password"
PLANTED = "src/Data/SynthCo.Data.01/OUT-OF-SCOPE.md"


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, text=True).stdout.strip()


@contextlib.contextmanager
def on(host: str, account: str):
    with mock.patch.object(machine, "hostname", return_value=host), \
            mock.patch.object(machine, "windows_account", return_value=account):
        yield


def discover(db, repo) -> models.WfJobExecution:
    with mock.patch.object(settings, "compare_public_nuget_feed", False):
        token = repositories_service.start_rescan(repo)
        db.commit()
        execution = runtime.launch_job(db, "phase0-repository-discovery", {
            "engagement_id": ENGAGEMENT, "repository_id": str(repo.id), "ingest_token": token,
            "lookup_offline": True, "prepare_conversion": False}, triggered_by="manual")
        db.commit()
    return execution


def path(name: str) -> str:
    return synth.path_of(name)


def listed(solution: Path) -> dict[str, str]:
    """{project path: GUID} of every project a solution file lists, by its Project line."""
    found = re.findall(r'^Project\("\{[^}]+\}"\) = "[^"]*", "([^"]+)", "(\{[^}]+\})"',
                       solution.read_text(encoding="utf-8-sig"), re.M)
    return {p.replace("\\", "/"): guid for p, guid in found}


def fixture_guid(name: str) -> str:
    return "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"synthco/{name}")).upper() + "}"


@contextlib.contextmanager
def stand_in_dotnet(builds: list, tests: list):
    """`dotnet build` and `dotnet test`, stood in for: green, one passing test per test project, so this machine's
    runtimes do not matter (app.toolchain, Part P). Each build records the solution asked for and the projects it
    lists in that tree (None when the tree has no such file)."""
    def build(tree, solution, timeout=1800):
        file = Path(tree) / solution
        builds.append((solution, set(listed(file)) if file.is_file() else None))
        return dotnet.Run(True, 0, "stood in")

    def run_tests(tree, project, trx, timeout=1800, filter=None):
        tests.append(project)
        trx.parent.mkdir(parents=True, exist_ok=True)
        trx.write_text("<TestRun />\n", encoding="utf-8")
        return dotnet.Run(True, 0, "stood in"), dotnet.TestResults(total=1, passed=1, passed_tests=[f"{project}:Adds"])

    with mock.patch.object(dotnet, "build", side_effect=build), mock.patch.object(dotnet, "test", side_effect=run_tests), \
            mock.patch.object(dotnet, "shutdown_build_servers"), mock.patch.object(toolchain, "blocking", return_value=None):
        yield


@slow
class ConversionScopeAtScale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name).resolve() / "SynthCo170"
        synth.generate(cls.root, solutions=True, test_classes=True)
        # The repository's own note in a project that will be left out: never overwritten.
        (cls.root / PLANTED).write_text("Our own notes about this project.\n", encoding="utf-8")
        git(cls.root, "init", "-q", "-b", "main")
        git(cls.root, "add", "-A")
        git(cls.root, "-c", "user.name=Dev", "-c", "user.email=dev@client-a.example", "commit", "-qm", "base")

        cls.tag = uuid.uuid4().hex[:6]
        cls.ann = (rf"CORP\ann{cls.tag}", f"HOST-A-{cls.tag}", f"ann-{cls.tag}")
        cls.ben = (rf"CORP\ben{cls.tag}", f"HOST-B-{cls.tag}", f"ben-{cls.tag}")
        cls.db = SessionLocal()
        cls.users = {}
        for (account, host, login), name in ((cls.ann, "Ann"), (cls.ben, "Ben")):
            cls.users[login] = service.create_user(cls.db, login=login, name=name, windows_account=account, role="developer",
                                                   host_names=[host], password=PASSWORD, must_change_password=False).id
        cls.db.add(models.Engagement(id=ENGAGEMENT, client_name="Test engagement (scope)",
                                     target_platform="Linux / OpenShift Container Platform 4", default_posture="lift-and-shift"))
        cls.db.commit()
        cls.repo = repositories_service.register_local_path(
            cls.db, cls.db.get(models.Engagement, ENGAGEMENT), RegisterLocalPathRequest(source_type="local_path", local_path=str(cls.root)))
        cls.repo.owner_user_id, cls.repo.registered_host = cls.users[cls.ann[2]], cls.ann[1]
        from app.repositories import owners

        cls.db.query(models.RepositoryOwner).filter_by(repository_id=cls.repo.id).delete()
        owners.add_registrant(cls.db, cls.repo)          # its one owner, as registering by the API makes it
        cls.db.commit()
        with on(cls.ann[1], cls.ann[0]):                 # on Ann's machine, as her registration runs it
            cls.discovery = discover(cls.db, cls.repo)
        cls.db.refresh(cls.repo)
        cls.url = f"/api/repositories/{cls.repo.id}/scope"
        cls.projects = scope._projects(cls.db, cls.repo.id)
        cls.all = [p["path"] for p in cls.projects]

    @classmethod
    def tearDownClass(cls):
        cls.db.rollback()
        engagement = cls.db.get(models.Engagement, ENGAGEMENT)
        if engagement is not None:
            deletion.delete(cls.db, deletion.engagement_plan(cls.db, engagement), engagement.client_name, via="test")
        for user_id in cls.users.values():
            cls.db.execute(text("update activity_records set user_id = null where user_id = :u"), {"u": user_id})
            cls.db.execute(text("delete from users where id = :u"), {"u": user_id})
        cls.db.commit()
        cls.db.close()
        cls.tmp.cleanup()

    # ---------- helpers

    def client(self, who) -> Client:
        client = Client(app)
        with on(who[1], who[0]):
            answer = client.post("/api/auth/sign-in", {"login": who[2], "password": PASSWORD})
        self.assertEqual(answer.status, 200, answer.body)
        return client

    def save(self, who, excluded, version, reason=None, launch=None):
        """A save through the API. The conversion-rescope job a changed scope starts is stood in for (`launch`, or
        nothing run): these tests prepare the conversions themselves, in order (test 7 runs the job's step)."""
        from app.routers import conversion as conversion_router

        client = self.client(who)
        with on(who[1], who[0]), \
                mock.patch.object(conversion_router, "_launch", side_effect=launch or (lambda db, bt, job, params: "not-run")):
            return client.request("PUT", self.url, {"excluded": sorted(excluded), "reason": reason},
                                  headers={"If-Match": str(version)})

    def tree(self) -> dict:
        self.db.expire_all()
        return scope.tree(self.db, self.db.get(models.Repository, self.repo.id))

    def closure(self, kept: set[str]) -> set[str]:
        """The kept projects and everything they depend on."""
        depends = {p["path"]: p["dependsOn"] for p in self.projects}
        out, stack = set(), list(kept)
        while stack:
            p = stack.pop()
            if p not in out:
                out.add(p)
                stack += depends[p]
        return out

    # The scope test 2 saves: the Web applications, the Workers and the test project no solution lists, with
    # everything they need: kept projects of several solutions, and one of none. Left out: the legacy applications,
    # their data layer, the databases, and the other tests.
    LOOSE = path(synth.TESTS[19])

    def kept(self) -> set[str]:
        return self.closure({path(n) for n in synth.WEB_APPS + synth.WORKERS} | {self.LOOSE})

    # ---------- the tests, in order

    def test_1_a_repository_nobody_has_scoped_converts_everything(self):
        self.assertEqual(self.discovery.batch_status, "COMPLETED", self.discovery.exit_message)
        tree = self.tree()
        self.assertEqual((tree["version"], tree["saved"], tree["totals"]["projects"], tree["totals"]["excluded"]), (0, None, 170, 0))
        self.assertEqual(sorted(s["name"] for s in tree["solutions"]),
                         ["SynthCo.Database", "SynthCo.Legacy", "SynthCo.Web", "SynthCo.Workers"])
        shared = next(p for p in tree["projects"] if p["path"] == path(synth.CORE[0]))
        self.assertEqual(len(shared["solutions"]), 3)
        conversion = scope.for_conversion(self.db, self.repo)
        # Every conversion builds its own solution, in-scope.sln (2026-11-23): with a full scope, every .NET project
        # (.csproj, .vbproj); the database and shared projects are listed as not converted by this track instead.
        self.assertEqual((conversion["excluded"], conversion["build"], conversion["kept"]), ([], "in-scope.sln", 170))
        not_converted = sorted(p["path"] for p in conversion["notConverted"])
        self.assertTrue(not_converted and all(not p.endswith((".csproj", ".vbproj")) for p in not_converted), not_converted)
        self.assertEqual(len(conversion["keptProjects"]) + len(not_converted), 170)
        from app.engine.inputs.collect import collect
        model = collect(self.db, self.repo)
        self.assertEqual((model["scope"]["excluded"], model["scope"]["build"]), ([], "in-scope.sln"))
        self.assertEqual(sorted(p["path"] for p in model["scope"]["notConverted"]), not_converted)
        self.assertEqual(len(model["projects"]), 170)

    def test_2_save_is_refused_while_a_dependency_is_excluded_with_every_problem_listed_then_accepted(self):
        # Deselect all, then select a few projects: each needs projects that stay excluded.
        few = {path(synth.WEB_APPS[0]), path(synth.WORKERS[0]), path(synth.SERVICES[4])}
        excluded = set(self.all) - few
        expected = scope.problems(self.projects, excluded)
        refused = self.save(self.ann, excluded, 0)
        self.assertEqual(refused.status, 422, refused.body)
        detail = refused.json()["detail"]
        self.assertEqual(len(detail), len(expected))                          # every problem, together
        self.assertGreater(len(detail), 3)
        self.assertEqual({d["code"] for d in detail}, {"SCOPE_INVALID"})
        self.assertEqual({d["project"] for d in detail}, few)                 # each kept project, by its dependencies
        self.assertTrue(all(d["dependency"] in excluded for d in detail))
        self.assertEqual(self.tree()["version"], 0)                           # nothing saved

        # Fixed: everything the kept projects need is kept too.
        fixed = set(self.all) - self.kept()
        self.assertEqual(scope.problems(self.projects, fixed), [])
        saved = self.save(self.ann, fixed, 0, reason="The legacy web estate is retired next year.")
        self.assertEqual(saved.status, 200, saved.body)
        self.assertEqual(saved.json()["version"], 1)
        tree = self.tree()
        self.assertEqual((tree["totals"]["excluded"], tree["saved"]["by"], tree["saved"]["reason"]),
                         (len(fixed), f"Ann ({self.ann[2]})", "The legacy web estate is retired next year."))
        self.assertEqual(tree["saved"]["on"], self.ann[1])

    def test_3_deselect_all_is_refused_and_nothing_changes(self):
        refused = self.save(self.ann, self.all, 1)
        self.assertEqual(refused.status, 422, refused.body)
        self.assertIn("NOTHING_KEPT", {d["problem"] for d in refused.json()["detail"]})
        self.assertEqual(self.tree()["version"], 1)

    def test_4_a_non_owners_save_and_a_save_after_someone_else_saved_are_refused(self):
        tree = self.tree()
        excluded = {p["path"] for p in tree["projects"] if p["excluded"]}
        by_ben = self.save(self.ben, excluded, 1)
        self.assertEqual(by_ben.status, 403, by_ben.body)
        stale = self.save(self.ann, excluded - {path(synth.OTHER[0][0])}, 0)    # made from the copy before test 2's save
        self.assertEqual((stale.status, stale.code), (409, "STALE_COPY"), stale.body)
        self.assertIn("someone else", stale.message)
        self.assertEqual(self.tree()["version"], 1)

    def test_5_the_work_list_marks_excluded_findings_and_counts_them(self):
        artifact = store.latest(self.db, self.repo.id, "item-occurrences")
        client = self.client(self.ann)
        with on(self.ann[1], self.ann[0]):
            rows = client.request("GET", f"/api/results/{artifact.artifact_id}/work-items?limit=500").json()
            totals = client.request("GET", f"/api/results/{artifact.artifact_id}/work-items/totals").json()
        excluded = {p["path"] for p in self.tree()["projects"] if p["excluded"]}
        marked = [r for r in rows["items"] if r["outOfScope"]]
        self.assertTrue(marked, "the excluded projects have findings")
        self.assertEqual({r["project"] for r in marked}, {r["project"] for r in rows["items"]} & excluded)
        self.assertTrue(all(r["project"] not in excluded for r in rows["items"] if not r["outOfScope"]))
        self.assertEqual(rows["total"], rows["matching"])                    # kept visible: nothing filtered out
        found = [r for r in marked if r["state"] == "found" and not (r["fileCount"] and r["possibleCount"] == r["fileCount"])]
        self.assertEqual(totals["out_of_scope_items"], len(found))
        self.assertEqual(totals["out_of_scope_projects"], len(excluded))
        self.assertEqual(self.tree()["totals"]["workItemsOutOfScope"], len(found))

    def test_6_preparation_writes_one_solution_of_the_kept_projects_and_the_package_step_runs(self):
        excluded = set(self.all) - self.kept()
        kept = set(self.all) - excluded
        solutions = {p["path"]: p["solutions"] for p in self.projects}
        self.assertEqual(solutions[self.LOOSE], [])                           # kept, and in no solution
        self.assertEqual({s for p in kept for s in solutions[p]},             # kept, across several solutions
                         {"SynthCo.Legacy.sln", "SynthCo.Web.sln", "SynthCo.Workers.sln"})
        # No solution of the repository holds every kept project, nor every kept unit test project.
        self.assertFalse(any(kept <= {p for p in kept if s in solutions[p]} for s in synth.SOLUTIONS))
        self.assertEqual(planner._unit_test_projects(self.db, self.repo.id, excluded), [self.LOOSE])
        builds, tests = [], []
        with mock.patch.object(convert, "check_advisories", return_value=[]), \
                mock.patch.object(siblings, "detect", return_value=[]), stand_in_dotnet(builds, tests), \
                on(self.ann[1], self.ann[0]):                    # on Ann's machine, where her conversions are
            done = convert.prepare(self.db, ENGAGEMENT, self.repo.slug, when_run="new", lookups_from_discovery=True)
        self.assertEqual((done["action"], done["number"]), ("prepared", 1))
        record, wt = done["scope"], Path(done["worktree"])
        self.assertEqual(set(record["excluded"]), excluded)
        self.assertEqual(record["decidedBy"], f"Ann ({self.ann[2]})")

        # One solution, at the root, listing exactly the kept projects: each shared project once, with the GUID its
        # solutions give it; the one no solution lists with a GUID made from its path. No solution filter.
        self.assertEqual((record["build"], done["solution"]), ("in-scope.sln", "in-scope.sln"))
        own = listed(wt / "in-scope.sln")
        self.assertEqual(set(own), kept)
        self.assertEqual(len(re.findall(r"^Project\(", (wt / "in-scope.sln").read_text(encoding="utf-8"), re.M)), len(kept))
        self.assertEqual(own[path(synth.CORE[0])], fixture_guid(synth.CORE[0]))
        self.assertEqual(own[self.LOOSE], "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"in-scope.sln/{self.LOOSE}")).upper() + "}")
        self.assertEqual(list(wt.rglob("*.slnf")), [])
        self.assertNotIn("filters", record)
        if shutil.which("dotnet"):
            self.assert_msbuild_builds(wt, kept)

        # The package step ran: planned on the kept projects, building that solution at the baseline (where it is
        # copied in) and after each change, and testing every kept unit test project.
        self.assertNotIn("skipped", done["packageStep"])
        plan = self.db.get(models.ConversionPlan, uuid.UUID(done["planId"]))
        self.assertEqual((plan.ordering["solution"], plan.ordering["unit_test_projects"]), ("in-scope.sln", [self.LOOSE]))
        self.assertTrue(plan.baseline["passed"], plan.baseline)
        self.assertEqual(plan.baseline["commit"], done["baseline"])
        self.assertTrue(builds)
        self.assertEqual(builds, [("in-scope.sln", kept)] * len(builds))
        self.assertEqual(set(tests), {self.LOOSE})

        # An OUT-OF-SCOPE.md in each excluded project's folder, never over the repository's own.
        for p in excluded - {PLANTED.rsplit("/", 1)[0] + "/SynthCo.Data.01.csproj"}:
            note = (wt / p).parent / "OUT-OF-SCOPE.md"
            text_ = note.read_text(encoding="utf-8")
            self.assertIn("outside the scope of this conversion", text_)
            self.assertIn(f"Ann ({self.ann[2]})", text_)
            self.assertIn("The legacy web estate is retired next year.", text_)
            self.assertIn("not part of the converted build", text_)
        self.assertEqual((wt / PLANTED).read_text(encoding="utf-8"), "Our own notes about this project.\n")
        self.assertIn(PLANTED, record["files"]["kept"])
        self.assertEqual(git(wt, "log", "-1", "--format=%ae", "--", "in-scope.sln"), "platform@modernization.local")

        # The instructions build that solution, name the projects left out, and say nothing else about them.
        instructions = (wt / ".github/copilot-instructions.md").read_text(encoding="utf-8")
        self.assertIn("## Conversion scope", instructions)
        self.assertIn("Build and test only `in-scope.sln` (`dotnet build in-scope.sln`, `dotnet test in-scope.sln`), never "
                      "the repository's other solutions", instructions)
        self.assertIn("**Never change, retarget or fix a project outside the scope**", instructions)
        self.assertIn("stop and say so", instructions)
        # Every excluded project by name and path, with who excluded them, when and the reason, where the agent reads
        # first: the instructions; and the same list in the decision sheet and the runbook.
        sheet = (wt / ".github/platform-inputs/decision-sheet.md").read_text(encoding="utf-8")
        runbook = Path(done["runbook"]).read_text(encoding="utf-8")
        for text_ in (instructions, sheet, runbook):
            for p in excluded:
                self.assertIn(f"| {Path(p).stem} | `{p}` |", text_)
            self.assertIn(f"Left out by Ann ({self.ann[2]}) on ", text_)
            self.assertIn("Reason: The legacy web estate is retired next year.", text_)
        # No work item points at an excluded project's files, whatever kind of file.
        folders = [p.rsplit("/", 1)[0] + "/" for p in excluded]
        for skill in (wt / ".github/upgrades/skills").glob("*.md"):
            body = skill.read_text(encoding="utf-8")
            leaked = [p for p in excluded if f"({p})" in body or f"`{p}`" in body or f"| {p} |" in body]
            leaked += [f for f in folders if f"`{f}" in body]
            self.assertEqual(leaked, [], skill.name)

        # The package step plans only the kept projects' packages. Offline, the fixture's packages have no upgrade to
        # plan: one is recorded for a kept project and one for an excluded one.
        kept_one, left_one = path(synth.SERVICES[0]), path(synth.DATA[0])
        ids = dict(self.db.execute(text("SELECT relative_path, id FROM projects WHERE repository_id = :r AND relative_path = ANY(:p)"),
                                   {"r": self.repo.id, "p": [kept_one, left_one]}).all())
        for project in (kept_one, left_one):
            self.db.add(models.PackageAssessment(id=f"scope-test:{project}", repository_id=self.repo.id, project_id=ids[project],
                                                 package_id="Polly", current_version="7.2.4", recommended_version="8.4.0",
                                                 outcome="upgrade_safe", confidence=1))
        self.db.commit()
        try:
            everything, _, _ = planner.package_moves(self.db, self.repo.id, "net8.0", "net10.0", [], drift=[])
            scoped, _, _ = planner.package_moves(self.db, self.repo.id, "net8.0", "net10.0", [], drift=[], excluded_projects=excluded)
        finally:
            self.db.rollback()
            self.db.execute(text("DELETE FROM package_assessments WHERE id LIKE 'scope-test:%'"))
            self.db.commit()
        projects_of = lambda found: {o[1] for p in found.values() for o in p["occurrences"]}     # noqa: E731
        self.assertEqual(projects_of(everything), {kept_one, left_one})
        self.assertEqual(projects_of(scoped), {kept_one})
        # Saving a changed scope now would prepare the next conversion, superseding this one, not yet run.
        on_save = self.client_get()["on_save"]
        self.assertEqual((on_save["prepares"], on_save["supersedes"]), (2, 1))

    def assert_msbuild_builds(self, wt: Path, kept: set[str]) -> None:
        """The real MSBuild reads the conversion's solution: it lists the kept projects, and its build of the solution
        builds each one, in Debug (the solution's metaproject, without restoring or compiling)."""
        listing = subprocess.run(["dotnet", "sln", "in-scope.sln", "list"], cwd=wt, capture_output=True, text=True)
        self.assertEqual(listing.returncode, 0, listing.stdout + listing.stderr)
        self.assertEqual({line.strip().replace("\\", "/") for line in listing.stdout.splitlines()
                          if line.strip().endswith("proj")}, kept)
        metaproj = wt / "in-scope.sln.metaproj"
        try:
            validated = subprocess.run(["dotnet", "msbuild", "in-scope.sln", "-t:ValidateSolutionConfiguration", "-nologo",
                                        "-v:q"], cwd=wt, capture_output=True, text=True, env={**os.environ, "MSBuildEmitSolution": "1"})
            self.assertEqual(validated.returncode, 0, validated.stdout + validated.stderr)
            meta = metaproj.read_text(encoding="utf-8-sig")
            references = re.findall(r'<ProjectReference Include="([^"]+)">\s*(?:<[^>]+>[^<]*</[^>]+>\s*)*?'
                                    r'<AdditionalProperties>Configuration=Debug; Platform=AnyCPU</AdditionalProperties>', meta)
            self.assertEqual({Path(r).resolve().relative_to(wt.resolve()).as_posix() for r in references}, kept)
        finally:
            for leftover in (metaproj, wt / "in-scope.sln.metaproj.tmp"):
                leftover.unlink(missing_ok=True)

    def client_get(self) -> dict:
        client = self.client(self.ann)
        with on(self.ann[1], self.ann[0]):
            return client.request("GET", self.url).json()

    def rescope(self, launched: dict) -> dict:
        """What the conversion-rescope job a save launched runs: its one step, conversion-preparation, for real."""
        from app.steps import conversion_preparation

        context = type("Context", (), {"parameters": launched, "database_url": settings.database_url,
                                       "job_execution_id": str(uuid.uuid4())})()
        with mock.patch.object(convert, "check_advisories", return_value=[]), \
                mock.patch.object(siblings, "detect", return_value=[]), stand_in_dotnet([], []), \
                on(self.ann[1], self.ann[0]):                    # the job runs on Ann's machine, where it was queued
            result = conversion_preparation.run(context)
        self.assertEqual(result.exit_status, "COMPLETED", result.exit_message)
        attempt = json.loads((convert.conversions_dir(ENGAGEMENT, self.repo.slug) / conversion_preparation.LAST_PREPARE)
                             .read_text(encoding="utf-8"))
        self.assertEqual(attempt["status"], "prepared", attempt.get("message"))
        return convert.record(ENGAGEMENT, self.repo.slug, attempt["number"])

    def test_7_a_changed_scope_prepares_the_next_conversion_whether_the_current_one_was_run_or_not(self):
        launched = []
        back = path(synth.TESTS[0])                                           # re-include one test project
        excluded = {p["path"] for p in self.tree()["projects"] if p["excluded"]} - {back}
        self.assertEqual(scope.problems(self.projects, excluded), [])
        saved = self.save(self.ann, excluded, 1,
                          launch=lambda db, bt, job, params: launched.append((job, params)) or "job-1").json()
        self.assertEqual((saved["prepare_job_execution_id"], saved["conversion"], saved["supersedes"]), ("job-1", 2, 1))
        self.assertEqual(saved["reIncluded"], [back])
        job, params = launched[0]
        self.assertEqual((job, params["scope_version"]), ("conversion-rescope", "2"))
        # What that job runs: conversion 2, with the new scope; conversion 1 kept with its own, superseded.
        done = self.rescope(params)
        self.assertEqual(done["number"], 2)
        self.assertNotIn(back, done["scope"]["excluded"])
        self.assertIn(back, listed(Path(done["worktree"]) / "in-scope.sln"))
        self.assertFalse((Path(done["worktree"]) / back).parent.joinpath("OUT-OF-SCOPE.md").exists())
        one = convert.record(ENGAGEMENT, self.repo.slug, 1)
        self.assertIn(back, one["scope"]["excluded"])
        self.assertEqual(one["supersededBy"]["number"], 2)

        # Run: someone commits on conversion 2's branch. A new save prepares conversion 3; conversion 2 keeps its scope.
        wt = Path(done["worktree"])
        (wt / "src" / "Web" / "converted.txt").write_text("converted\n", encoding="utf-8")
        git(wt, "add", "-A")
        git(wt, "-c", "user.name=Dev", "-c", "user.email=dev@client-a.example", "commit", "-qm", "convert")
        launched.clear()
        again = self.save(self.ann, excluded | {back}, 2,
                          launch=lambda db, bt, job, params: launched.append((job, params)) or "job-2").json()
        self.assertEqual((again["prepare_job_execution_id"], again["conversion"], again["supersedes"]), ("job-2", 3, 2))
        third = self.rescope(launched[0][1])
        self.assertIn(back, third["scope"]["excluded"])
        two = convert.record(ENGAGEMENT, self.repo.slug, 2)
        self.assertEqual(two["scope"]["excluded"], done["scope"]["excluded"])
        self.assertEqual(two["supersededBy"]["number"], 3)
        self.assertEqual(convert.status(two)["state"], "run")

    def test_8_the_verifier_builds_and_tests_the_conversions_solution_and_does_not_count_the_excluded_projects(self):
        from app.engine import verifier
        from app.engine.verifier import rediscovery

        rec = convert.record(ENGAGEMENT, self.repo.slug, 2)    # the one run (test 7)
        left = rec["scope"]["excluded"]
        kept_tests, left_test = [path(synth.TESTS[0]), self.LOOSE], path(synth.TESTS[25])   # Web's, and in no solution
        self.assertIn(left_test, left)
        kept_lib, left_lib = path(synth.SERVICES[0]), path(synth.DATA[3])

        def model(items):
            return {"items": [{"id": "hardcoded-windows-path", "name": "A Windows path", "occurrences": [
                        {"project": p, "file": p.rsplit("/", 1)[0] + "/Clock.cs", "value": None, "lines": [{"line": 3}]}
                        for p in items], "impact": []}],
                    "projects": [{"path": p, "framework": "net10.0" if p not in left else "net48"} for p in self.all],
                    "deltas": [], "packages": []}

        # As re-discovery finds them: no solution of the repository holds every unit test project.
        snaps = iter([{"model": model([kept_lib, left_lib]), "solution": None, "unit_test_projects": kept_tests + [left_test]},
                      {"model": model([left_lib]), "solution": None, "unit_test_projects": kept_tests + [left_test]}])
        built = []

        def build_and_test(tree, solution, projects, out):
            built.append((Path(out).name, solution, list(projects), set(listed(Path(tree) / solution))))
            return {"built": True, "buildExit": 0, "projects": {p: {"ran": True, "exit": 0, "total": 4} for p in projects}, "trx": []}

        with mock.patch.object(rediscovery, "snapshot", side_effect=lambda *a, **k: next(snaps)), \
                mock.patch.object(verifier, "build_and_test", side_effect=build_and_test):
            report = convert.verify(self.db, ENGAGEMENT, self.repo.slug, "conversion/2", refresh_baseline=True)

        kept = set(self.all) - set(left)
        tip, base = next(b for b in built if b[0] == "clean"), next(b for b in built if b[0] == "measured")
        self.assertEqual(tip[1:], ("in-scope.sln", kept_tests, kept))          # the clean re-run builds the solution
        self.assertEqual(base[1:], ("in-scope.sln", kept_tests, kept))         # and so does the base commit's
        rd = report["rediscovery"]
        self.assertEqual(rd["resolved"], [[kept_lib, "hardcoded-windows-path"]])
        self.assertEqual(rd["remaining"], [])                                # the excluded finding is not remaining
        self.assertEqual(rd["outOfScope"], [[left_lib, "hardcoded-windows-path"]])
        self.assertFalse(set(rd["offTarget"]) & set(left))                   # left on its framework, not counted
        self.assertEqual(report["scope"]["testProjectsLeftOut"], [left_test])
        self.assertEqual(report["scope"]["built"], "in-scope.sln")
        written = set(rec["scope"]["files"]["written"])
        self.assertFalse(written & {f["path"] for f in report["diff"].get("files", [])})
        self.assertTrue(written <= set(report["excludedPaths"]))
        scope_check = next(c for c in report["checks"] if c["id"] == "scope")
        self.assertEqual((scope_check["state"], report["scopeViolations"]), ("pass", []))   # nothing changed in one
        md = (planner.RUNS / ENGAGEMENT / self.repo.slug / "verification" / "conversion-2" / "VERIFICATION.md").read_text(encoding="utf-8")
        self.assertNotIn("Conversion done with", md)                 # not said which assistant: not named
        self.assertIn("## Conversion scope", md)
        self.assertIn(f"{len(left)} project(s) were left out of this conversion's scope", md)

    # A full rescan of the 170 projects, unused-code-and-vulnerability-analysis (step 9) included: past 10 minutes on a
    # slower machine (2026-12-09: stopped at 10 minutes inside that step; the first discovery took about 45 minutes).
    @time_limit(minutes=60)
    def test_9_a_rescan_keeps_the_scope_flags_a_new_project_and_drops_one_that_is_gone(self):
        before = {p["path"] for p in self.tree()["projects"] if p["excluded"]}
        gone = path(synth.LEGACY_APPS[9])                                     # excluded, and nothing depends on it
        self.assertIn(gone, before)
        shutil.rmtree(self.root / gone.rsplit("/", 1)[0])
        extra = self.root / "src" / "Extra" / "SynthCo.Extra"
        extra.mkdir(parents=True)
        (extra / "SynthCo.Extra.csproj").write_text('<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
                                                    '    <TargetFramework>net8.0</TargetFramework>\n  </PropertyGroup>\n</Project>\n',
                                                    encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "-c", "user.name=Dev", "-c", "user.email=dev@client-a.example", "commit", "-qm", "change projects")
        execution = discover(self.db, self.db.get(models.Repository, self.repo.id))
        self.assertEqual(execution.batch_status, "COMPLETED", execution.exit_message)

        tree = self.tree()
        now = {p["path"] for p in tree["projects"] if p["excluded"]}
        self.assertEqual(now, before - {gone})                               # the scope kept; the gone one dropped out
        self.assertEqual(tree["gone"], [gone])
        new = [p for p in tree["projects"] if p["new"]]
        self.assertEqual([(p["path"], p["excluded"]) for p in new], [("src/Extra/SynthCo.Extra/SynthCo.Extra.csproj", False)])
        self.assertEqual(tree["totals"]["new"], 1)

    def test_9z_claude_code_gets_the_scope_in_its_instructions_and_settings_and_an_edit_inside_an_excluded_project_fails(self):
        """36-COPILOT-ENHANCED-CONVERSION Parts O and Q, on 170 projects: every conversion is prepared for both engines;
        Claude Code's instructions name every excluded project and its settings deny edits there; a branch Claude Code
        edited inside one is NOT PROVEN, the files named, and the verification records the assistant."""
        from app.engine import verifier
        from app.engine.inputs import claude
        from app.engine.verifier import rediscovery

        client = self.client(self.ann)
        with on(self.ann[1], self.ann[0]):
            answer = client.request("PUT", f"/api/repositories/{self.repo.id}/conversion-engine", {"engine": "claude-code"})
        self.assertIn(answer.status, (404, 405), answer.body)                # no engine to choose any more

        self.db.expire_all()
        with mock.patch.object(convert, "check_advisories", return_value=[]),                 mock.patch.object(siblings, "detect", return_value=[]), stand_in_dotnet([], []):
            with on(self.ann[1], self.ann[0]):                   # on Ann's machine, where her conversions are
                done = convert.prepare(self.db, ENGAGEMENT, self.repo.slug, when_run="next", lookups_from_discovery=True)
        n = done["number"]
        both = done["engines"]
        self.assertEqual((n, both["claude-code"]["instructions"]), (4, claude.INSTRUCTIONS))
        self.assertTrue(all(both[e]["prepared"] for e in ("github-copilot", "claude-code")))
        wt, left = Path(done["worktree"]), done["scope"]["excluded"]
        self.assertTrue((wt / ".github" / "copilot-instructions.md").exists())           # both engines' inputs
        self.assertTrue((wt / claude.INSTRUCTIONS).exists())
        self.assertEqual(git(wt, "log", "-1", "--format=%s", done["head"]), convert.INPUTS_COMMIT)
        instructions = (wt / claude.INSTRUCTIONS).read_text(encoding="utf-8")
        self.assertIn("## Conversion scope", instructions)
        for p in left:
            self.assertIn(f"| `{p}` |", instructions)
        self.assertIn(f"Left out by Ann ({self.ann[2]}) on ", instructions)
        deny = json.loads((wt / claude.SETTINGS).read_text(encoding="utf-8"))["permissions"]["deny"]
        for p in left:
            self.assertTrue(f"Edit(/{p.rsplit('/', 1)[0]}/**)" in deny or f"Edit(/{p})" in deny, p)
        self.assertIn("Bash(git push *)", deny)
        runbook = Path(done["runbook"]).read_text(encoding="utf-8")
        self.assertIn("## A. GitHub Copilot", runbook)
        self.assertIn("## B. Claude Code", runbook)
        self.assertIn("## Conversion scope: the projects left out", runbook)

        # The agent's branch edits a kept project and, against the rules, an excluded one.
        left_lib = path(synth.DATA[3])
        self.assertIn(left_lib, left)
        inside = left_lib.rsplit("/", 1)[0] + "/Changed.cs"
        (wt / inside).write_text("class Changed { }\n", encoding="utf-8")
        (wt / "src" / "Web" / "converted-again.txt").write_text("converted\n", encoding="utf-8")
        git(wt, "add", "-A")
        git(wt, "-c", "user.name=Dev", "-c", "user.email=dev@client-a.example", "commit", "-qm", "applying-x: convert")
        snapshot = {"model": {"items": [], "projects": [{"path": p, "framework": "net10.0"} for p in self.all],
                              "deltas": [], "packages": []}, "solution": None, "unit_test_projects": [self.LOOSE]}

        def build_and_test(tree, solution, projects, out):
            return {"built": True, "buildExit": 0, "projects": {p: {"ran": True, "exit": 0, "total": 4} for p in projects}, "trx": []}

        with mock.patch.object(rediscovery, "snapshot", side_effect=lambda *a, **k: json.loads(json.dumps(snapshot))),                 mock.patch.object(verifier, "build_and_test", side_effect=build_and_test):
            report = convert.verify(self.db, ENGAGEMENT, self.repo.slug, f"conversion/{n}", refresh_baseline=True,
                                    assistant="claude-code")
        check = next(c for c in report["checks"] if c["id"] == "scope")
        self.assertEqual(check["state"], "fail")
        self.assertIn(inside, check["detail"])
        self.assertEqual(report["scopeViolations"], [inside])
        self.assertEqual(report["verdict"], "NOT PROVEN")
        self.assertEqual((report["engine"], report["assistant"]), ("claude-code", "claude-code"))
        self.assertEqual(convert.record(ENGAGEMENT, self.repo.slug, n)["assistant"]["engine"], "claude-code")
        md = (planner.RUNS / ENGAGEMENT / self.repo.slug / "verification" / f"conversion-{n}" / "VERIFICATION.md").read_text(encoding="utf-8")
        self.assertIn("Conversion done with: Claude Code.", md)
        self.assertIn("## Scope violations", md)
        self.assertIn(f"- `{inside}`", md)


if __name__ == "__main__":
    unittest.main()
