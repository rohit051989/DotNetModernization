"""baseline-verification: the step's artifact body (with a stand-in build, nothing is run), and that it is wired the way the
repository's other steps are: a registration file, a job, a result type and the owner-only policy. No database."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import yaml

from app.auth import policy
from app.results import store
from app.steps import baseline_verification as step

APP = Path(step.__file__).resolve().parents[1]


def fake_build(ready=True, results=None):
    results = results or {}

    def check(machine, projects):
        needs = [] if ready else [{"key": "node", "kind": "missing", "message": "node missing", "projects": [p["path"] for p in projects]}]
        return {"ready": ready, "needs": needs, "machine": machine, "summary": "ok" if ready else "node missing"}

    def run_project(folder, ignore_scripts=True, repo_root=None):
        return results.get(folder.parent.name + "/" + folder.name) or results["default"]
    return SimpleNamespace(check=check, run_project=run_project, facts=lambda: {"node": "22", "npm": "10"})


class Verify(unittest.TestCase):
    def test_counts_projects_and_tests(self):
        passed = {"ok": True, "steps": [], "tests": {"passed": 3, "failed": 0, "skipped": 0, "total": 3}, "testRunner": "vitest"}
        failed = {"ok": False, "steps": [], "tests": {"passed": 1, "failed": 2, "skipped": 0, "total": 3}, "testRunner": "jest"}
        root = Path(tempfile.mkdtemp())
        build = fake_build(results={f"{root.name}/web": passed, f"{root.name}/admin": failed, "default": passed})
        body = step.verify(build, root, [{"path": "web/package.json"}, {"path": "admin/package.json"}], install_scripts=False)
        self.assertEqual(body["summary"], {"projects": 2, "passed": 1, "failed": 1, "blocked": 0,
                                           "tests": {"passed": 4, "failed": 2, "skipped": 0, "total": 6}})
        self.assertEqual(body["artifactType"], "baseline-verification")
        json.dumps(body)

    def test_a_machine_without_node_blocks_and_runs_nothing(self):
        build = fake_build(ready=False)
        build.run_project = lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run"))
        body = step.verify(build, Path("."), [{"path": "web/package.json"}], install_scripts=False)
        self.assertEqual(body["projects"][0]["status"], "blocked")
        self.assertEqual(body["summary"]["blocked"], 1)
        self.assertFalse(body["toolchain"]["ready"])


class Wiring(unittest.TestCase):
    def test_registration_matches_the_step(self):
        registration = json.loads((APP / "steps" / "baseline-verification.registration.json").read_text(encoding="utf-8"))
        self.assertEqual(registration["step_name"], "baseline-verification")
        # The step's number is the one the lifecycle gives its slug, never a number written here: steps get renumbered
        # whenever one is inserted before them (CLAUDE.md rule 12).
        seeded = yaml.safe_load((APP / "seed" / "data" / "lifecycle_steps.yaml").read_text(encoding="utf-8"))["steps"]
        number = next(s["lifecycle_step_no"] for s in seeded if s["step_name"] == "baseline-verification")
        self.assertEqual(registration["lifecycle_step_no"], number)
        self.assertEqual(registration["adapter_config"]["entrypoint"], "app.steps.baseline_verification:run")
        self.assertEqual(registration["produces"], [{"artifact_type": step.ARTIFACT_TYPE, "artifact_version": step.ARTIFACT_VERSION}])

    def test_job_runs_the_step_and_asks_for_its_parameters(self):
        job = yaml.safe_load((APP / "jobs" / "baseline-verification.yaml").read_text(encoding="utf-8"))
        self.assertEqual([f["step"] for f in job["flow"]], ["baseline-verification"])
        names = {p["name"] for p in job["parameters"]}
        self.assertTrue({"engagement_id", "repository_id", "tech_stack", "install_scripts", "run_token"} <= names)

    def test_result_type_and_owner_policy(self):
        self.assertIn("baseline-verification", store.REPOSITORY_TYPES)
        key = ("POST", "/api/repositories/{repository_id}/baseline-verification")
        self.assertEqual(policy.RULES[key], policy.RULES[("POST", "/api/repositories/{repository_id}/rescan")])
        self.assertIn(key, policy.ON_ITS_MACHINE)


if __name__ == "__main__":
    unittest.main()
