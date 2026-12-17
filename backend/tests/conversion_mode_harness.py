"""What the conversion modes' tests share (app.engine.modes): a two-project repository with its own .github/ and
CLAUDE.md, a developer on a simulated machine who registers it through the API, a second developer and an admin on
another machine, the actions that take a mode (Register, rescan, Start the next conversion, a scope change), a neutral
stand-in extension for a second mode, and checks of which inputs a conversion's worktree holds.

Not a test module: tests/test_conversion_modes.py and an installation-specific extension's own tests use it. The jobs
are the real ones, run before each call returns (tests.asgi_client); only builds, tests, the advisory check and sibling
detection are stood in for (tests.test_scope_change.stood_in).
"""
import contextlib
import hashlib
import tempfile
import uuid
from pathlib import Path
from unittest import mock

from sqlalchemy import text

from app import models
from app.auth import service
from app.db import SessionLocal
from app.deletion import service as deletion
from app.engine import convert, paths, stages
from app.main import app
from app.workflow.runtime import service as runtime
from tests.asgi_client import Client
from tests.test_scope_change import DISCOVERY, PASSWORD, SDK, git, on, stood_in

FILES = {
    "App/App.csproj": SDK,
    "App/Clock.cs": "namespace App;\npublic class Clock { public System.DateTime Now() => System.DateTime.Now; }\n",
    "Lib/Lib.csproj": SDK,
    "Lib/Thing.cs": "namespace Lib;\npublic class Thing { public System.DateTime At() => System.DateTime.Now; }\n",
    # The repository's own: never removed or changed by a preparation, whatever the mode.
    ".github/workflows/ci.yml": "name: ci\non: [push]\njobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: dotnet build\n",
    "CLAUDE.md": "# This repository\n\nBuild with dotnet build.\n",
}
OWN = (".github/workflows/ci.yml", "CLAUDE.md")
LIB = "Lib/Lib.csproj"
# Where GitHub Copilot's generated inputs go (app.engine.paths), and Claude Code's.
COPILOT_GENERATED = (paths.COPILOT_INSTRUCTIONS, paths.SKILLS_DIR, paths.ENGINE_STATE_DIR, paths.PLATFORM_INPUTS_DIR)
CLAUDE_GENERATED = (paths.CLAUDE_DIR,)


STAND_IN = "extension-x"
STAND_IN_DIR = ".extension-x"


class _StandIn:
    """A neutral installation-specific extension (app.extensions) with an input set: a second conversion mode for the
    shared tests, which never name a real extension. It runs in Claude Code, as a real one may."""
    id = STAND_IN

    def label(self):
        return "Extension X"

    def enabled(self):
        return True

    def problems(self):
        return []

    def manifest_path(self):
        return f"{STAND_IN_DIR}/inputs-manifest.json"

    def input_set(self, model, repository_root, copilot_files, items):
        listed = "".join(f"- {name}\n" for name in sorted(items_names(items)))
        return {f"{STAND_IN_DIR}/work.md": "# The work\n\nConvert the repository, one work item at a time:\n\n" + listed}

    def runbook_section(self, record):
        return "## C. Extension X\n\nRun it from the worktree.\n"

    def assistant(self):
        return STAND_IN

    def runs_in(self):
        return "claude-code"

    def work_items(self, files):
        return {}


def items_names(items) -> list[str]:
    return [str(i.get("name") or i.get("item") or "") for i in items if isinstance(i, dict)]


@contextlib.contextmanager
def stand_in_extension():
    """The stand-in as the only extension present and enabled here."""
    from app import extensions

    hooks = _StandIn()
    with mock.patch.object(extensions, "_descriptions", return_value=[("standin", {"id": STAND_IN, "inputPaths": [STAND_IN_DIR + "/"]})]), \
            mock.patch.object(extensions, "loaded", return_value=[hooks]):
        yield hooks


def configured(value: str):
    """CONVERSION_MODES, as backend/.env would set it."""
    return mock.patch("app.config.settings.conversion_modes", value)


class ModeRepositories:
    """Mixed into a unittest.TestCase: setUpClass calls start(engagement id), tearDownClass calls stop()."""

    @classmethod
    def start(cls, engagement: str):
        cls.engagement = engagement
        cls.patches = stood_in()
        for p in cls.patches:
            p.start()
        cls.tmp = tempfile.TemporaryDirectory()
        tag = uuid.uuid4().hex[:6]
        cls.ann = (rf"CORP\ann{tag}", f"HOST-A-{tag}", f"ann-{tag}")
        cls.other = (rf"CORP\cal{tag}", cls.ann[1], f"cal-{tag}")           # a developer, not the owner, same machine
        cls.admin = (rf"CORP\bea{tag}", f"HOST-B-{tag}", f"bea-{tag}")      # an admin on another machine
        cls.db = SessionLocal()
        cls.users = [service.create_user(cls.db, login=login, name=name, windows_account=account, role=role,
                                         host_names=[host], password=PASSWORD, must_change_password=False).id
                     for (account, host, login), name, role in ((cls.ann, "Ann", "developer"), (cls.other, "Cal", "developer"),
                                                                 (cls.admin, "Bea", "admin"))]
        cls.db.add(models.Engagement(id=engagement, client_name=f"Test engagement ({engagement})",
                                     target_platform="Linux / OpenShift Container Platform 4", default_posture="lift-and-shift"))
        cls.db.commit()

    @classmethod
    def stop(cls):
        cls.db.rollback()
        engagement = cls.db.get(models.Engagement, cls.engagement)
        if engagement is not None:
            deletion.delete(cls.db, deletion.engagement_plan(cls.db, engagement), engagement.client_name, via="test")
        for user_id in cls.users:
            cls.db.execute(text("update activity_records set user_id = null where user_id = :u"), {"u": user_id})
            cls.db.execute(text("delete from users where id = :u"), {"u": user_id})
        cls.db.commit()
        cls.db.close()
        for p in cls.patches:
            p.stop()
        cls.tmp.cleanup()

    @classmethod
    def make_repository(cls, name: str, extra: dict | None = None) -> Path:
        """A two-project repository with its own .github/workflows and CLAUDE.md (and `extra` files), committed."""
        root = Path(cls.tmp.name).resolve() / name
        for rel, body in {**FILES, **(extra or {})}.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body, encoding="utf-8")
        git(root, "init", "-q", "-b", "main")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "base")
        return root

    @classmethod
    def request(cls, who: tuple, method: str, url: str, body=None, version=None):
        client = Client(app)
        with on(who[1], who[0]):
            signed = client.post("/api/auth/sign-in", {"login": who[2], "password": PASSWORD})
            assert signed.status == 200, signed.body
            return client.request(method, url, body, headers={"If-Match": str(version)} if version is not None else None)

    @classmethod
    def register(cls, root: Path, mode: str | None, expect: int = 202):
        """Registers `root` as Ann, through the API, as the Register drawer does: its first discovery runs before the call
        returns and prepares conversion 1. A refusal (`expect` other than 202) returns the answer."""
        body = {"source_type": "local_path", "local_path": str(root), **({"conversion_mode": mode} if mode else {})}
        answer = cls.request(cls.ann, "POST", f"/api/engagements/{cls.engagement}/repositories/register", body)
        if expect != 202:
            assert answer.status == expect, answer.body
            return answer
        assert answer.status == 202, answer.body
        execution = cls.db.get(models.WfJobExecution, uuid.UUID(answer.json()["job_execution_id"]))
        cls.db.refresh(execution)
        assert execution.batch_status == "COMPLETED", execution.exit_message
        return cls.db.get(models.Repository, uuid.UUID(answer.json()["repository_id"]))

    # ---------- reading what a conversion holds

    def records(self, repo) -> dict[int, dict]:
        return {r["number"]: r for r in convert.records(self.engagement, repo.slug)}

    def executions(self, repo, job: str = DISCOVERY) -> list:
        self.db.expire_all()
        return runtime.list_executions(self.db, job_name=job, repository_id=str(repo.id), limit=100)

    def completed(self, execution_id) -> None:
        execution = self.db.get(models.WfJobExecution, uuid.UUID(str(execution_id)))
        self.db.refresh(execution)
        self.assertEqual(execution.batch_status, "COMPLETED", execution.exit_message)

    @staticmethod
    def committed(worktree: Path, where: tuple[str, ...]) -> list[str]:
        """The files the branch holds under `where` (paths in the worktree)."""
        return git(worktree, "ls-files", "--", *where).splitlines()

    def assert_only(self, rec: dict, *, copilot: bool, claude: bool, extension: str | None = None) -> None:
        """The conversion's worktree and branch hold only the inputs of its mode; the repository's own files stay."""
        wt = Path(rec["worktree"])
        # Generated: on the branch and not at the baseline (the repository's own .claude/ files, if any, are not).
        own = set(git(wt, "ls-tree", "-r", "--name-only", rec["baseline"]).splitlines())
        copilot_files = [f for f in self.committed(wt, COPILOT_GENERATED) if f not in own]
        claude_files = [f for f in self.committed(wt, CLAUDE_GENERATED) if f not in own]
        self.assertEqual(bool(copilot_files), copilot, copilot_files)
        self.assertEqual(bool(claude_files), claude, claude_files)
        self.assertEqual((wt / paths.COPILOT_INSTRUCTIONS).exists(), copilot)
        if not any(f.startswith(".claude/") for f in own):
            self.assertEqual((wt / paths.CLAUDE_DIR).exists(), claude)
        if extension is not None:
            from app import extensions

            self.assertTrue(self.committed(wt, tuple(p.rstrip("/") for p in extensions.input_paths(extension))))
        for own in OWN:                                       # the repository's own, as committed, unchanged
            self.assertEqual((wt / own).read_text(encoding="utf-8").replace("\r\n", "\n"), FILES[own], own)
        self.assertEqual(git(wt, "diff", "--name-only", rec["baseline"], "HEAD", "--", *OWN), "")

    def fingerprint(self, repo, rec: dict) -> dict:
        """Everything of a conversion a preparation could change: every file in its folder, its branch's tip, its
        worktree's status and its stored stages."""
        folder = Path(rec["folder"])
        files = {p.relative_to(folder).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                 for p in sorted(folder.rglob("*")) if p.is_file() and "/.git/" not in p.as_posix()}
        self.db.expire_all()
        fresh = self.db.get(models.Repository, repo.id)
        checkout = convert.checkout_of(self.db, fresh, rec)          # its own checkout, whoever scanned last
        return {"files": files, "branch": git(checkout, "rev-parse", f"refs/heads/{rec['branch']}"),
                "status": git(Path(rec["worktree"]), "status", "--porcelain=v1", "--untracked-files=all"),
                "stages": stages.listing(self.db, fresh, rec["number"], [stages.REVIEW, stages.CONVERSION])}

    # ---------- the actions that take a mode

    def rescan(self, repo, mode: str | None = None, who: tuple | None = None):
        return self.request(who or self.ann, "POST", f"/api/repositories/{repo.id}/rescan", {"mode": mode} if mode else None)

    def start_next(self, repo, mode: str | None = None):
        return self.request(self.ann, "POST", f"/api/repositories/{repo.id}/conversions", {"mode": mode} if mode else None)

    def change_scope(self, repo, excluded: list[str], version: int, mode: str | None = None):
        return self.request(self.ann, "PUT", f"/api/repositories/{repo.id}/scope",
                            {"excluded": excluded, "reason": "a scope change", **({"mode": mode} if mode else {})}, version)

    def launched(self, answer, key: str = "job_execution_id") -> None:
        """The action was accepted, and the job it launched completed."""
        self.assertIn(answer.status, (200, 202), answer.body)
        self.completed(answer.json()[key])

    def run_conversion(self, rec: dict) -> str:
        """An engine's work on the branch: one commit; the conversion now counts as run."""
        wt = Path(rec["worktree"])
        (wt / "App" / "Converted.cs").write_text("namespace App;\npublic class Converted { }\n", encoding="utf-8")
        git(wt, "add", "App/Converted.cs")
        git(wt, "commit", "-qm", "convert")
        self.assertEqual(convert.status(rec)["state"], "run")
        return git(wt, "rev-parse", "HEAD")
