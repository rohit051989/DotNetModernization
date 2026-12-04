"""Review findings 3 to 9 (2026-12-03), reproduced on a made-up layered repository (tests/fixtures/layered_repository.py)
scanned by the real discovery job, with the test projects left out of the conversion's scope.

Runs in this run's own schema. Run from backend/:  python -m unittest tests.test_layered_conversion -v
Set LAYERED_DUMP to a folder to write both engines' inputs there for reading.
"""
import datetime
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
from app.config import settings
from app.db import SessionLocal
from app.engine import engines, inputs
from app.engine.inputs import claude, collect, render
from tests.fixtures import layered_repository as fixture


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@client-a.example", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


class LayeredRepository(unittest.TestCase):
    TAG = uuid.uuid4().hex[:6]
    ENGAGEMENT = f"t-layered-{TAG}"
    FEED = fixture.FEED.format(tag=TAG)

    @classmethod
    def setUpClass(cls):
        from app.repositories import service as repositories_service
        from app.repositories.schemas import RegisterLocalPathRequest
        from app.scope import service as scope_service
        from app.workflow.runtime import service as runtime

        cls.tmp = Path(tempfile.mkdtemp(prefix="layered-"))
        cls.root = cls.tmp / "quotes"
        fixture.write(cls.root, cls.TAG)
        _git(cls.root, "init", "-q", "-b", "main")
        _git(cls.root, "add", "-A", "-f")
        _git(cls.root, "commit", "-qm", "a made-up layered .NET Framework repository")
        cls.db = SessionLocal()
        now = datetime.datetime.now(datetime.timezone.utc)
        for package_id, versions in fixture.LOOKUPS.items():
            cls.db.add(models.PackageLookupCache(feed_url_normalised=cls.FEED, package_id=package_id, versions=list(versions),
                                                 metadata_=versions, fetched_at=now, lookup_rule=2))
        cls.db.add(models.Engagement(id=cls.ENGAGEMENT, client_name="Test engagement (layered)",
                                     target_platform="Linux / OpenShift Container Platform 4", default_posture="lift-and-shift"))
        cls.db.commit()
        cls.repo = repositories_service.register_local_path(cls.db, cls.db.get(models.Engagement, cls.ENGAGEMENT),
                                                            RegisterLocalPathRequest(source_type="local_path", local_path=str(cls.root)))
        cls.db.commit()
        with mock.patch.object(settings, "compare_public_nuget_feed", False):
            token = repositories_service.start_rescan(cls.repo)
            cls.db.commit()
            cls.execution = runtime.launch_job(cls.db, "phase0-repository-discovery", {
                "engagement_id": cls.ENGAGEMENT, "repository_id": str(cls.repo.id), "ingest_token": token,
                "lookup_offline": True, "prepare_conversion": False}, triggered_by="manual")
            cls.db.commit()
        cls.db.refresh(cls.repo)
        cls.saved = scope_service.save(cls.db, cls.repo, fixture.SCOPE_EXCLUDED, "the tests are not ours to convert", "0")

    @classmethod
    def tearDownClass(cls):
        from app.deletion import service as deletion

        cls.db.rollback()
        cls.db.execute(text("delete from package_lookup_cache where feed_url_normalised = :f"), {"f": cls.FEED})
        cls.db.commit()
        engagement = cls.db.get(models.Engagement, cls.ENGAGEMENT)
        if engagement is not None:
            with mock.patch.object(deletion, "_remove_files", return_value={"worktrees": [], "branches": [], "folders": []}):
                deletion.delete(cls.db, deletion.engagement_plan(cls.db, engagement), engagement.client_name, via="test")
        cls.db.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ---- helpers

    def both(self, model: dict) -> dict[str, dict[str, str]]:
        """Both engines' files, through inputs.build: the self-containedness and secret checks refuse otherwise."""
        files = {engine: inputs.build(model, Path(self.repo.local_path), [], engine) for engine in engines.ENGINES}
        dump = os.environ.get("LAYERED_DUMP")
        if dump:
            import json
            Path(dump).mkdir(parents=True, exist_ok=True)
            (Path(dump) / "model.json").write_text(json.dumps(model, indent=1, default=str), encoding="utf-8")
            rows = self.db.execute(text("SELECT signal_name, source_path, value, evidence FROM fingerprint_signals "
                                        "WHERE repository_id = :r ORDER BY 1, 2, 3"), {"r": self.repo.id}).all()
            (Path(dump) / "signals.json").write_text(json.dumps([list(r) for r in rows], indent=1, default=str),
                                                     encoding="utf-8")
            for engine, texts in files.items():
                for rel, body in texts.items():
                    target = Path(dump) / engine / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(body, encoding="utf-8")
        return files

    def model(self) -> dict:
        return collect.collect(self.db, self.repo)

    # ---- the tests

    def inputs(self) -> tuple[dict, dict[str, dict[str, str]]]:
        model = self.model()
        return model, self.both(model)

    @staticmethod
    def one(files: dict[str, str], suffix: str) -> str:
        return next(body for rel, body in files.items() if rel.endswith(suffix))

    @staticmethod
    def skill(files: dict[str, str], engine: str, name: str) -> str:
        return files[f".github/upgrades/skills/{name}.md" if engine == engines.COPILOT else claude.skill_path(name)]

    @staticmethod
    def section(text_: str, heading: str) -> str:
        return text_.split(heading, 1)[1].split("\n## ", 1)[0]

    # ---- the tests

    def test_0_the_scan_completes(self):
        self.assertEqual(self.execution.batch_status, "COMPLETED", self.execution.exit_message)
        files = self.both(self.model())
        self.assertTrue(files[engines.COPILOT])

    def test_3_a_web_projects_format_dependent_work_follows_its_host_move(self):
        """Finding 3: the WCF web project becomes SDK-style in its move to ASP.NET Core, not in the SDK-style conversion;
        the package work items that change it run after that move, and none claims the conversion for it."""
        model, files = self.inputs()
        plan = [w["name"] for w in render.work_items(model)]
        host = plan.index("applying-wcf-host-aspnetcore-web-host")
        for name in ("applying-package-replacement-publisher-suggested", "applying-package-upgrade-breaking-bump-and-adapt"):
            self.assertGreater(plan.index(name), host, plan)
        self.assertEqual(render.format_transitions(model), {
            "Common/Common.csproj": "applying-sdk-style-project-conversion",
            "Core/Core.csproj": "applying-sdk-style-project-conversion",
            "Data/Data.csproj": "applying-sdk-style-project-conversion",
            fixture.WEB_PROJECT: "applying-wcf-host-aspnetcore-web-host"})
        for engine, texts in files.items():
            with self.subTest(engine=engine):
                bump = self.section(self.skill(texts, engine, "applying-package-upgrade-breaking-bump-and-adapt"),
                                    "## Prerequisites")
                self.assertIn(f"`{fixture.WEB_PROJECT}` becomes SDK-style only in `applying-wcf-host-aspnetcore-web-host`",
                              bump)
                # The SDK-style conversion is a prerequisite only for the projects it converts.
                self.assertNotIn(f"`{fixture.WEB_PROJECT}` SDK-style, which this change needs", bump)
                self.assertIn("it makes `Core/Core.csproj` SDK-style, which this change needs there", bump)
                for name in plan:
                    pre = self.section(self.skill(texts, engine, name), "## Prerequisites")
                    for line in pre.splitlines():
                        if "`applying-sdk-style-project-conversion`" in line and "an ordering rule" in line:
                            item = next(w["item"] for w in render.work_items(model) if w["name"] == name)
                            self.assertTrue({o["project"] for o in item["occurrences"]} - {fixture.WEB_PROJECT},
                                            f"{name} claims the SDK-style conversion for the web project only")
                sheet = self.one(texts, "decision-sheet.md")
                self.assertIn("the instruction for packages.config: 2 project(s), each in the same task as its conversion "
                              "to an SDK-style project; 1 classic web project(s) in the task that makes each SDK-style: "
                              f"`{fixture.WEB_PROJECT}` in `applying-wcf-host-aspnetcore-web-host`", sheet)
                addendum = self.one(texts, "assessment-addendum.md")
                self.assertIn(f"| `{fixture.WEB_PROJECT}` | old-style | yes | `applying-wcf-host-aspnetcore-web-host` |",
                              addendum)
                migration = self.section(self.skill(texts, engine, "applying-packagereference-migration"), "## Places")
                self.assertEqual(migration.count("\n- `"), 2, migration)

    def test_4_package_places_name_the_package_never_a_packages_config_line(self):
        model, files = self.inputs()
        for item in model["items"]:
            if item["id"].startswith("package-"):
                for o in item["occurrences"]:
                    self.assertFalse((o.get("file") or "").endswith("packages.config"), o)
        for engine, texts in files.items():
            for name in ("applying-package-replacement-publisher-suggested", "applying-package-upgrade-breaking-bump-and-adapt"):
                with self.subTest(engine=engine, skill=name):
                    places = self.section(self.skill(texts, engine, name), "## Places")
                    self.assertNotIn("packages.config:", places)
                    self.assertIn("- `Core/Core.csproj` (Core/Core.csproj): `", places)

    def test_5_one_verdict_per_package_version(self):
        """Finding 5: the retired logging package is replaced, with the publisher's replacement, in every project, the web
        project that references it by path included; the package with no supported version and no replacement is left
        unchanged in every project, and the assembly table says the same."""
        model, files = self.inputs()
        replacement = next(i for i in model["items"] if i["id"] == "package-replacement-required")
        logging = {o["project"]: o["value"] for o in replacement["occurrences"] if o["value"].startswith("Legacy.Logging ")}
        self.assertEqual(sorted(logging), ["Common/Common.csproj", "Core/Core.csproj", fixture.WEB_PROJECT])
        self.assertEqual(len(set(logging.values())), 1, logging)
        self.assertTrue(next(iter(logging.values())).endswith("replacement Modern.Logging 3.0.0"))
        webapi = {o["value"] for o in replacement["occurrences"] if o["value"].startswith("Legacy.WebApi ")}
        self.assertEqual(len(webapi), 1, webapi)
        plan = render.plan_item(replacement)
        self.assertEqual(sorted(o["project"] for o in plan["unresolved"]), ["Common/Common.csproj", fixture.WEB_PROJECT])
        self.assertTrue(all(o["value"].startswith("Legacy.WebApi ") for o in plan["unresolved"]))
        for engine, texts in files.items():
            with self.subTest(engine=engine):
                addendum = self.one(texts, "assessment-addendum.md")
                self.assertIn("(`Legacy.Logging` 2.0.1): replace it with Modern.Logging 3.0.0", addendum)
                self.assertIn("(`Legacy.WebApi` 5.2.2): no replacement is known", addendum)

    def test_6_test_projects_left_out(self):
        """Finding 6: saving a scope that leaves out the kept projects' test projects warns; the inputs say plainly that
        in-scope.sln holds no test project; characterization tests are asked for per behaviour, not per site."""
        warnings = self.saved["warnings"]
        self.assertEqual([w["code"] for w in warnings], ["TESTS_LEFT_OUT"])
        self.assertEqual(sorted(warnings[0]["projects"]), sorted(fixture.TEST_PROJECTS))
        model, files = self.inputs()
        self.assertEqual(model["scope"]["tests"], [])
        for engine, texts in files.items():
            with self.subTest(engine=engine):
                instructions = self.one(texts, "copilot-instructions.md" if engine == engines.COPILOT else "CLAUDE.md")
                self.assertIn("holds no test project", instructions)
                addendum = self.one(texts, "assessment-addendum.md")
                self.assertIn("one characterization test for each distinct behaviour the sites have, not one per site",
                              addendum)

    def test_7_the_bridge_names_what_blocks_netstandard(self):
        """Finding 7: the libraries on the bridge that cannot build for netstandard2.0 as the conversion leaves them are
        listed with each blocker, for a person to decide first."""
        model, files = self.inputs()
        blockers = {(lib["project"], b["what"]) for lib in model["class_libraries"] for b in lib.get("blockers") or []}
        self.assertEqual(blockers, {("Common/Common.csproj", "Legacy.WebApi 5.2.2"), ("Common/Common.csproj", "Vendor.Crypto"),
                                    ("Data/Data.csproj", "System.DirectoryServices (Active Directory) usage")})
        self.assertEqual(len(render.bridge_blocked(model)),
                         sum(len(lib.get("blockers") or []) for lib in model["class_libraries"]))
        for engine, texts in files.items():
            with self.subTest(engine=engine):
                sheet = self.one(texts, "decision-sheet.md")
                self.assertIn("### What blocks netstandard2.0", sheet)
                self.assertIn("| `Data/Data.csproj` | framework-only API left unchanged | System.DirectoryServices "
                              "(Active Directory) usage | `Data/People.cs:9` |", sheet)

    def test_8_the_wcf_services_are_the_places(self):
        model, files = self.inputs()
        item = next(i for i in model["items"] if i["id"] == "wcf-service")
        self.assertEqual([o["file"] for o in item["occurrences"]], ["Services/AccountService.svc", "Services/QuoteService.svc"])
        for engine, texts in files.items():
            with self.subTest(engine=engine):
                places = self.section(self.skill(texts, engine, render.skill_name(item["resolution"]["id"])), "## Places")
                self.assertIn("`service QuoteService: contract IQuoteService in Services/IQuoteService.cs; implemented in "
                              "Services/QuoteService.svc.cs; hosted by Services/QuoteService.svc`", places)
                self.assertNotIn("no host found", places)

    def test_9_projects_not_converted_are_counted_apart(self):
        model, files = self.inputs()
        self.assertEqual([p["path"] for p in render.listed_out(model)], fixture.TEST_PROJECTS)
        # Still left out, with every protection: only the counting and listing put it apart.
        self.assertIn("Build/Scan.proj", [p["path"] for p in model["scope"]["excluded"]])
        self.assertEqual([p["path"] for p in model["scope"]["notConverted"]], fixture.NOT_CONVERTED)
        for engine, texts in files.items():
            for name in ("decision-sheet.md", "assessment-addendum.md"):
                with self.subTest(engine=engine, file=name):
                    body = self.one(texts, name)
                    scope = self.section(body, "## Conversion scope")
                    self.assertIn("2 project(s) are outside this conversion's scope", scope)
                    self.assertNotIn("Build/Scan.proj", scope)
                    self.assertIn("| Scan | `Build/Scan.proj` |", self.section(body, "## Not converted by this track"))

    def test_2_an_accounts_group_check_through_the_directory_helper_is_a_place_of_the_identity_work_item(self):
        """Item 2 (2026-12-04): the code reads one account's groups (memberof) through its own directory helper. With
        identity-provider-claims chosen, that check is the identity work item's place in both engines; the helper itself,
        a group's members and another person's details stay under "Leave unchanged"."""
        self.db.query(models.EngagementDecision).filter_by(engagement_id=self.ENGAGEMENT).delete()
        self.db.add(models.EngagementDecision(engagement_id=self.ENGAGEMENT, item_id="directory-services-usage",
                                              resolution_id="identity-provider-claims", status="approved",
                                              approver_name="Test", rationale="chosen for the test"))
        self.db.commit()
        try:
            model, files = self.inputs()
            item = next(i for i in model["items"] if i["id"] == "directory-services-usage")
            plan = render.plan_item(item)
            places = sorted(render._site(o, (o["lines"] or [None])[0]).strip("`") for o in plan["apply"])
            self.assertEqual(places, ["Data/PersonLookup.cs:13"])
            kept = sorted({o["file"] for o in plan["unresolved"]})
            self.assertEqual(kept, ["Data/DirectoryHelper.cs", "Data/People.cs"])
            for engine, texts in files.items():
                with self.subTest(engine=engine):
                    skill = self.skill(texts, engine, "applying-identity-provider-claims")
                    self.assertIn("- `Data/PersonLookup.cs:13` (Data/Data.csproj): `directory group membership of one "
                                  "account (memberOf)`", self.section(skill, "## Places"))
                    unchanged = self.section(skill, "## Leave unchanged")
                    self.assertIn("`Data/DirectoryHelper.cs:", unchanged)
                    self.assertIn("`Data/People.cs:9`", unchanged)
                    self.assertNotIn("PersonLookup.cs:2", unchanged)   # GetTeamMembers and GetPersonMail are no places
                    self.assertIn("for any other account it keeps the directory lookup", " ".join(skill.split()))
        finally:
            self.db.query(models.EngagementDecision).filter_by(engagement_id=self.ENGAGEMENT).delete()
            self.db.commit()

    def test_windows_service_guidance_reaches_both_engines(self):
        """The windows-service default's guidance (2026-12-03), from the catalog, in both engines' work item."""
        resolution = self.db.get(models.ItemResolution, "worker-service-daemon-container")
        item = self.db.get(models.CatalogItem, "windows-service")
        self.assertIn("BackgroundService", resolution.engine_guidance or "")
        self.assertIn("/health/ready", resolution.engine_guidance)
        self.assertNotIn("worker-service-daemon-container", render.allowlist())
        model = self.model()
        model["items"].append({
            "id": item.id, "name": item.name, "category": item.category, "scope": item.scope,
            "guidance": item.engine_guidance, "ordering": [], "decided": False,
            "resolution": {"id": resolution.id, "name": resolution.name, "guidance": resolution.engine_guidance,
                           "consumer_impact": resolution.consumer_impact, "container_ready": resolution.container_ready,
                           "phase": resolution.phase},
            "alternatives": [], "occurrences": [{"project": fixture.WEB_PROJECT, "file": None, "value": None,
                                                 "certainty": "confirmed", "lines": []}], "impact": []})
        for engine, texts in self.both(model).items():
            with self.subTest(engine=engine):
                body = " ".join(self.skill(texts, engine, "applying-worker-service-daemon-container").split())
                self.assertIn("Make the service a .NET Worker Service on the target framework", body)
                self.assertIn("what `OnStart` set up goes in `StartAsync`", body)
                self.assertIn(" ".join(item.engine_guidance.split()[:12]), body)


class StageFolderAndGit(unittest.TestCase):
    """Item 3 (2026-12-03): the stage folder is in the worktree's local exclude file, never in a tracked .gitignore, and
    the verifier names any file committed under it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="stages-git-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "first")
        self.wt = self.tmp / "wt"
        _git(self.repo, "worktree", "add", "-q", "-b", "conversion/1", str(self.wt))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_stage_folder_is_excluded_locally_and_a_committed_one_is_a_failed_check(self):
        from app.engine import paths, stages
        from app.engine.verifier import stage_files_committed

        stages.prepare_folder(self.wt)
        stages.prepare_folder(self.wt)                   # twice: one line, never repeated
        exclude = (self.repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertEqual(exclude.splitlines().count(f"/{paths.STAGES_DIR}/"), 1)
        self.assertFalse((self.wt / ".gitignore").exists())
        (self.wt / paths.STAGES_DIR / "review").mkdir()
        (self.wt / paths.STAGES_DIR / "review" / "review.json").write_text("{}", encoding="utf-8")
        _git(self.wt, "add", "-A")
        self.assertEqual(_git(self.wt, "status", "--porcelain"), "")
        head = _git(self.wt, "rev-parse", "HEAD")
        self.assertEqual(stage_files_committed(self.wt, head), [])
        _git(self.wt, "add", "-f", f"{paths.STAGES_DIR}/review/review.json")
        _git(self.wt, "commit", "-qm", "an engine committed the review's file")
        self.assertEqual(stage_files_committed(self.wt, _git(self.wt, "rev-parse", "HEAD")),
                         [f"{paths.STAGES_DIR}/review/review.json"])


class SecretWalk(unittest.TestCase):
    """Item 6 (2026-12-03): the secret check's one walk finds the configuration files the ten `rglob` walks found, and
    never looks inside .git, bin, obj or packages."""

    def test_one_walk_finds_the_same_files_and_skips_build_output(self):
        from app.engine.inputs import secrets

        root = Path(tempfile.mkdtemp(prefix="walk-"))
        try:
            for rel in ("App/Web.config", "App/appsettings.Development.json", "App/Properties/launchSettings.json",
                        "deploy/SetParameters.Prod.xml", ".env", "App/bin/Debug/App.dll.config", "App/obj/x.config",
                        ".git/config", "packages/Some.Package/content/web.config", "App/readme.md"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text('<configuration><add key="Password" value="s3cret-value-1"/></configuration>'
                                        if rel.endswith(".config") else "x", encoding="utf-8")
            found = [f.relative_to(root).as_posix() for f in secrets.config_files(root)]
            self.assertEqual(sorted(found), sorted([".env", "App/Properties/launchSettings.json", "App/Web.config",
                                                    "App/appsettings.Development.json", "deploy/SetParameters.Prod.xml"]))
            self.assertEqual([v["file"] for v in secrets.repository_values(root)], ["App/Web.config"])
            self.assertNotIn("App/bin/Debug/App.dll.config", secrets.repository_paths(root))
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
