"""The npm pack's toolchain check and build and test run, with no real node or npm: every process is a stand-in."""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("npm_pack_build", PACK / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def project(scripts: dict | None, lock: bool = False) -> Path:
    root = Path(tempfile.mkdtemp())
    (root / "package.json").write_text(json.dumps({"name": "x", "scripts": scripts or {}}), encoding="utf-8")
    if lock:
        (root / "package-lock.json").write_text("{}", encoding="utf-8")
    return root


class Check(unittest.TestCase):
    def test_lowest_major(self):
        self.assertEqual(build.lowest_major(">=18"), 18)
        self.assertEqual(build.lowest_major("^20.11.0"), 20)
        self.assertEqual(build.lowest_major("18 || 20"), 18)
        self.assertIsNone(build.lowest_major(None))

    def test_ready_when_node_is_new_enough(self):
        result = build.check({"node": "22.1.0", "npm": "10.2.0"}, [{"path": "web", "enginesNode": ">=20"}])
        self.assertTrue(result["ready"])

    def test_missing_tool_blocks_everything(self):
        result = build.check({"node": None, "npm": "10"}, [{"path": "a"}, {"path": "b"}])
        self.assertFalse(result["ready"])
        self.assertEqual(result["needs"][0]["projects"], ["a", "b"])

    def test_engines_newer_than_machine_blocks_only_that_project(self):
        result = build.check({"node": "18.19.0", "npm": "10"}, [{"path": "old", "enginesNode": ">=16"}, {"path": "new", "enginesNode": ">=22"}])
        self.assertFalse(result["ready"])
        self.assertEqual(result["needs"][0]["projects"], ["new"])

    def test_facts_use_the_first_node_and_npm_on_path(self):
        def runner(command, **kw):
            return subprocess.CompletedProcess(command, 0, stdout="v22.1.0\n" if "node" in command[0] else "10.2.0\n", stderr="")
        found = build.facts(which=lambda name: f"/bin/{name}", runner=runner)
        self.assertEqual((found["node"], found["npm"]), ("22.1.0", "10.2.0"))
        self.assertIsNone(build.facts(which=lambda name: None)["node"])


class Plan(unittest.TestCase):
    def test_plan_reads_scripts_and_lockfile(self):
        p = build.plan(project({"build": "vite build", "test": "vitest run"}, lock=True))
        self.assertEqual(p["install"], ["npm", "ci"])
        self.assertEqual(p["build"], ["npm", "run", "build"])
        self.assertEqual(p["testRunner"], "vitest")

    def test_no_lockfile_means_install_and_no_scripts_means_none(self):
        p = build.plan(project({}))
        self.assertEqual(p["install"], ["npm", "install"])
        self.assertIsNone(p["build"])
        self.assertIsNone(p["test"])

    def test_a_workspace_package_uses_the_root_lock_file_s_manager_and_installs_at_the_root(self):
        root = Path(tempfile.mkdtemp())
        web = root / "packages" / "web"
        web.mkdir(parents=True)
        (web / "package.json").write_text(json.dumps({"scripts": {"build": "vite build", "test": "vitest"}}), encoding="utf-8")
        (root / "yarn.lock").write_text("# yarn lockfile v1\n", encoding="utf-8")
        p = build.plan(web, root)
        self.assertEqual((p["manager"], p["install"], p["installIn"], p["build"], p["test"]),
                         ("yarn", ["yarn", "install", "--frozen-lockfile"], root, ["yarn", "run", "build"], ["yarn", "test"]))
        (root / "yarn.lock").write_text("__metadata:\n  version: 6\n", encoding="utf-8")
        self.assertEqual(build.plan(web, root)["install"], ["yarn", "install", "--immutable"])
        (root / "yarn.lock").unlink()
        (root / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")
        self.assertEqual(build.plan(web, root)["install"], ["pnpm", "install", "--frozen-lockfile"])
        self.assertEqual(build.plan(web)["install"], ["npm", "install"])   # without the repository, only its own folder

    def test_cra_is_jest(self):
        self.assertEqual(build.plan(project({"test": "react-scripts test"}))["testRunner"], "jest")

    def test_counts(self):
        self.assertEqual(build.parse_test_counts("Tests:       1 failed, 4 passed, 5 total\n"), {"passed": 4, "failed": 1, "skipped": 0, "total": 5})
        self.assertEqual(build.parse_test_counts("      Tests  2 failed | 3 passed (5)\n")["total"], 5)
        self.assertIsNone(build.parse_test_counts("nothing here"))


class Run(unittest.TestCase):
    def test_runs_in_order_and_ignores_install_scripts(self):
        seen = []

        def fake(command, cwd, timeout):
            seen.append(command)
            out = "Tests:       3 passed, 3 total" if command[1] == "test" else ""
            return {"command": " ".join(command), "exitCode": 0, "seconds": 0.1, "timedOut": False, "outputTail": out}
        result = build.run_project(project({"build": "x", "test": "jest"}, lock=True), run=fake)
        self.assertTrue(result["ok"])
        self.assertEqual(seen[0], ["npm", "ci", "--ignore-scripts"])
        self.assertEqual(result["tests"]["passed"], 3)
        build.run_project(project({"build": "x"}, lock=True), ignore_scripts=False, run=lambda c, d, t: (seen.append(c) or
                          {"command": "", "exitCode": 0, "seconds": 0, "timedOut": False, "outputTail": ""}))
        self.assertEqual(seen[-2], ["npm", "ci"])

    def test_stops_at_first_failure(self):
        calls = []

        def fake(command, cwd, timeout):
            calls.append(command)
            return {"command": "", "exitCode": 1, "seconds": 0, "timedOut": False, "outputTail": "boom"}
        result = build.run_project(project({"build": "x", "test": "y"}, lock=True), run=fake)
        self.assertFalse(result["ok"])
        self.assertEqual(len(calls), 1)

    def test_missing_script_is_skipped_not_failed(self):
        ok = lambda c, d, t: {"command": "", "exitCode": 0, "seconds": 0, "timedOut": False, "outputTail": ""}
        result = build.run_project(project({}, lock=True), run=ok)
        self.assertTrue(result["ok"])
        self.assertTrue(result["steps"][1]["skipped"])

    def test_command_not_found_and_timeout(self):
        self.assertIsNone(build.run_command(["npm", "ci"], Path("."), which=lambda n: None)["exitCode"])

        def slow(*a, **k):
            raise subprocess.TimeoutExpired("npm", 1, output=b"partial")
        out = build.run_command(["npm", "ci"], Path("."), timeout=1, which=lambda n: "npm", runner=slow)
        self.assertTrue(out["timedOut"])
        self.assertIn("partial", out["outputTail"])


if __name__ == "__main__":
    unittest.main()
