"""The fingerprinting step's dispatcher (dispatch.py): a bypass to the unchanged .NET program, or that program and then
each enabled tech stack's own fingerprint. The .NET program and the stacks are replaced by fakes, so no build and no
database is needed."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

STEP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fingerprint_dispatch", STEP / "dispatch.py")
dispatch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dispatch)

RESULT = {"envelope_version": "1.0", "exit_status": "COMPLETED", "exit_message": "Fingerprinted 3 projects.",
          "metrics": {"read_count": 3}, "diagnostics": [{"level": "info", "code": "X", "message": "m", "ref": None}],
          "outputs": [{"artifact_type": "application-fingerprint", "artifact_version": "1.2.0", "uri": "file:///a.json"}]}
ORIGINAL_BYTES = json.dumps(RESULT, indent=2).encode("utf-8")  # not the dispatcher's own formatting, on purpose


class Fakes:
    def __init__(self, code=0, stdout=ORIGINAL_BYTES):
        self.code, self.stdout, self.seen_stdin, self.stacks = code, stdout, [], []

    def original(self, stdin):
        self.seen_stdin.append(stdin)
        return self.code, self.stdout

    def stack_runner(self, stack, context):
        self.stacks.append(stack)
        return {"projects": 2, "signals": 7, "warnings": ["analyzer was not run"],
                "summary": "7 signal(s) for 2 project(s)"}


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def stdin(self, stack_projects=None) -> bytes:
        inventory = Path(self.tmp.name) / "solution-project-inventory.json"
        document = {"projects": []}
        if stack_projects is not None:
            document["stack_projects"] = stack_projects
        inventory.write_text(json.dumps(document), encoding="utf-8")
        return json.dumps({"inputs": {"solution-project-inventory": {"uri": inventory.as_uri()}},
                           "parameters": {"repository_id": "r1"}, "database_url": "postgresql://x"}).encode("utf-8")

    def run_main(self, stdin, enabled="", fakes=None):
        fakes = fakes or Fakes()
        code, out = dispatch.main(stdin, {"ENABLED_TECH_STACKS": enabled}, fakes.original, fakes.stack_runner)
        return fakes, code, out

    # ---- the bypass: the original program's own output, byte for byte ----

    def test_nothing_enabled_is_a_bypass_with_the_input_and_output_untouched(self):
        stdin = self.stdin([{"tech_stack_id": "npm"}])
        fakes, code, out = self.run_main(stdin, enabled="")
        self.assertEqual((out, code, fakes.seen_stdin, fakes.stacks), (ORIGINAL_BYTES, 0, [stdin], []))

    def test_enabled_but_no_project_of_that_stack_is_a_bypass(self):
        for stack_projects in (None, [], [{"tech_stack_id": "java"}]):
            fakes, code, out = self.run_main(self.stdin(stack_projects), enabled="npm")
            self.assertEqual((out, fakes.stacks), (ORIGINAL_BYTES, []), stack_projects)

    def test_input_that_cannot_be_read_still_reaches_the_original_program_unchanged(self):
        fakes, code, out = self.run_main(b"\xff\xfe not json", enabled="npm")
        self.assertEqual((out, fakes.seen_stdin), (ORIGINAL_BYTES, [b"\xff\xfe not json"]))

    def test_a_dotnet_failure_stands_and_no_other_stack_is_fingerprinted(self):
        failed = Fakes(code=3, stdout=b"boom")
        fakes, code, out = self.run_main(self.stdin([{"tech_stack_id": "npm"}]), enabled="npm", fakes=failed)
        self.assertEqual((code, out, failed.stacks), (3, b"boom", []))

    def test_a_failed_result_stands_and_no_other_stack_is_fingerprinted(self):
        stdout = json.dumps({"exit_status": "FAILED", "exit_message": "no inventory"}).encode("utf-8")
        failed = Fakes(stdout=stdout)
        fakes, code, out = self.run_main(self.stdin([{"tech_stack_id": "npm"}]), enabled="npm", fakes=failed)
        self.assertEqual((out, failed.stacks), (stdout, []))

    # ---- an enabled stack with projects: the original result, plus what the stack did ----

    def test_an_enabled_stack_with_projects_runs_after_dotnet_and_is_reported(self):
        fakes, code, out = self.run_main(self.stdin([{"tech_stack_id": "npm"}]), enabled="npm")
        result = json.loads(out)
        self.assertEqual((code, fakes.stacks), (0, ["npm"]))
        self.assertEqual({k: v for k, v in result.items() if k != "diagnostics"},
                         {k: v for k, v in RESULT.items() if k != "diagnostics"})  # outputs, metrics, status unchanged
        codes = [d["code"] for d in result["diagnostics"]]
        self.assertEqual(codes, ["X", "TECH_STACK_FINGERPRINT", "TECH_STACK_FINGERPRINT_WARNING"])
        self.assertIn("7 signal(s) for 2 project(s)", result["diagnostics"][1]["message"])

    def test_a_stack_that_fails_is_reported_and_never_fails_the_step(self):
        fakes = Fakes()

        def broken(stack, context):
            raise RuntimeError("no database")
        code, out = dispatch.main(self.stdin([{"tech_stack_id": "npm"}]), {"ENABLED_TECH_STACKS": "npm"}, fakes.original, broken)
        result = json.loads(out)
        self.assertEqual((code, result["exit_status"]), (0, "COMPLETED"))
        self.assertEqual(result["diagnostics"][-1]["code"], "TECH_STACK_FINGERPRINT_FAILED")
        self.assertIn("no database", result["diagnostics"][-1]["message"])

    def test_another_step_uses_its_own_label_and_hook(self):
        fakes = Fakes()
        seen = []

        def runner(stack, context):
            seen.append(stack)
            return {"summary": "9 package assessment(s) for 1 project(s), 0 unknown", "warnings": []}
        code, out = dispatch.main(self.stdin([{"tech_stack_id": "npm"}]), {"ENABLED_TECH_STACKS": "npm"}, fakes.original,
                                  runner, label="DEPENDENCY")
        diagnostics = json.loads(out)["diagnostics"]
        self.assertEqual((seen, diagnostics[-1]["code"]), (["npm"], "TECH_STACK_DEPENDENCY"))
        self.assertIn("9 package assessment(s)", diagnostics[-1]["message"])

    # ---- impact-analysis: the .NET program runs only where it has its .NET input ----

    def impact_stdin(self, with_entry_points: bool, stack_projects=None) -> bytes:
        context = json.loads(self.stdin(stack_projects))
        if with_entry_points:
            context["inputs"]["entry-point-inventory"] = {"uri": "file:///e.json"}
        return json.dumps(context).encode("utf-8")

    def run_impact(self, stdin, enabled="npm", fakes=None):
        fakes = fakes or Fakes()
        code, out = dispatch.main(stdin, {"ENABLED_TECH_STACKS": enabled}, fakes.original, fakes.stack_runner, label="IMPACT",
                                  original_needs="entry-point-inventory")
        return fakes, code, out

    def test_without_the_net_input_a_react_repository_is_done_by_its_stack_alone(self):
        fakes, code, out = self.run_impact(self.impact_stdin(False, [{"tech_stack_id": "npm"}]))
        result = json.loads(out)
        self.assertEqual((code, fakes.seen_stdin, fakes.stacks), (0, [], ["npm"]))  # the .NET program was never run
        self.assertEqual(result["exit_status"], "COMPLETED")
        self.assertIn("not run", result["exit_message"])
        self.assertEqual(result["diagnostics"][-2]["code"], "TECH_STACK_IMPACT")

    def test_without_the_net_input_and_no_stack_to_run_the_step_fails_like_a_missing_required_input(self):
        for enabled, stack_projects in (("", [{"tech_stack_id": "npm"}]), ("npm", [])):
            fakes, code, out = self.run_impact(self.impact_stdin(False, stack_projects), enabled=enabled)
            result = json.loads(out)
            self.assertEqual((result["exit_status"], fakes.seen_stdin, fakes.stacks), ("FAILED", [], []), enabled)
            self.assertIn("entry-point-inventory", result["exit_message"])

    def test_with_the_net_input_the_net_program_runs_first_as_before(self):
        stdin = self.impact_stdin(True, [{"tech_stack_id": "npm"}])
        fakes, code, out = self.run_impact(stdin)
        self.assertEqual((fakes.seen_stdin, fakes.stacks), ([stdin], ["npm"]))
        self.assertEqual(json.loads(out)["exit_message"], "Fingerprinted 3 projects.")
        bypass, code, out = self.run_impact(self.impact_stdin(True), enabled="")  # nothing enabled: unchanged, byte for byte
        self.assertEqual(out, ORIGINAL_BYTES)

    def test_the_hook_is_a_file_named_for_it_in_the_stacks_pack(self):
        with self.assertRaises(FileNotFoundError):
            dispatch.run_stack("npm", {"database_url": "x", "parameters": {"repository_id": "r"}}, hook="no-such-hook")
        self.assertTrue((dispatch.ROOT / "techstacks" / "npm" / "dependency.py").is_file())
        self.assertTrue((dispatch.ROOT / "techstacks" / "npm" / "fingerprint.py").is_file())
        self.assertTrue((dispatch.ROOT / "techstacks" / "npm" / "hierarchy.py").is_file())
        self.assertTrue((dispatch.ROOT / "techstacks" / "npm" / "outbound.py").is_file())
        self.assertTrue((dispatch.ROOT / "techstacks" / "npm" / "tests.py").is_file())
        self.assertTrue((dispatch.ROOT / "techstacks" / "npm" / "impact.py").is_file())

    def test_every_registered_hook_has_its_file_and_its_program(self):
        """A registration naming a hook the pack lacks would only show up as a diagnostic on a React scan."""
        hooks = {}
        for path in sorted((STEP / "registration").glob("*.json")):
            command = json.loads(path.read_text(encoding="utf-8"))["adapter_config"]["command"]
            if "--hook" in command:
                hooks[path.stem] = (command[command.index("--hook") + 1], command[command.index("--original") + 1])
        self.assertEqual(hooks["test-coverage-assessment"][0], "tests")
        self.assertEqual(hooks["impact-analysis"][0], "impact")
        for step, (hook, original) in hooks.items():
            self.assertTrue((dispatch.ROOT / "techstacks" / "npm" / f"{hook}.py").is_file(), step)
            self.assertTrue(original.startswith("steps/step-003-fingerprinting/publish/"), step)

    # ---- the switch is read the way the backend reads it ----

    def test_the_setting_is_parsed_like_the_backends(self):
        self.assertEqual(dispatch.enabled_stacks({}), [])
        self.assertEqual(dispatch.enabled_stacks({"ENABLED_TECH_STACKS": " NPM , java,npm "}), ["java", "npm"])
        self.assertEqual(dispatch.enabled_stacks({"ENABLED_TECH_STACKS": "dotnet,npm"}), ["npm"])

    def test_a_missing_program_fails_the_step_the_way_the_adapter_did(self):
        original = dispatch.ORIGINAL
        try:
            dispatch.ORIGINAL = Path(self.tmp.name) / "nope.exe"
            code, out = dispatch.run_original(b"{}")
        finally:
            dispatch.ORIGINAL = original
        result = json.loads(out)
        self.assertEqual((code, result["exit_status"]), (0, "FAILED"))
        self.assertIn("Step executable not found", result["exit_message"])


if __name__ == "__main__":
    unittest.main()
