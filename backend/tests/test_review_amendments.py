"""The review's amendments, the two review findings of 2026-12-03, and what refuses an external preparation's output
(36-COPILOT-ENHANCED-CONVERSION "Review amendments, the external output and two review findings"). Fast: a fixed content
model, no database. Every name is made up.

- Amendments: valid ones (a correction, a file taken out, a work item for uncovered places, a move) change both engines'
  inputs identically and are recorded in the decision sheet with who agreed and why; invalid ones (a file of an
  excluded project, a secret, a platform id, another approach, a broken ordering rule, nobody agreeing) are refused each
  with its reason while the rest apply; each accepted one names the platform fix it suggests.
- Finding 1: a decided approach with an instruction whose places are all left unchanged had no work item, and the
  addendum named one that was never written. Now the addendum and the warning say so.
- Finding 2: a unit test file of a project left out of the scope was listed under a work item's "Files this changes".
- The external output: a provider name copied from configuration is not a secret; a connection string is, and "Redact
  and keep" replaces it by where it is.

Run from backend/:  python -m unittest tests.test_review_amendments -v
"""
import copy
import tempfile
import unittest
from pathlib import Path

from app.engine import engines, paths
from app.engine import inputs as engine_inputs
from app.engine.inputs import amend, claude, reorder, render, secrets

LIB, APP, OLD_TESTS = "src/Lib/Lib.csproj", "src/App/App.csproj", "tests/Old.Tests/Old.Tests.csproj"
OLD_TEST_FILE = "tests/Old.Tests/ClockTests.cs"


def _item(item_id: str, resolution_id: str, project: str, phase: int, file: str, lines=None, decided=False) -> dict:
    name = item_id.replace("-", " ").capitalize()
    return {
        "id": item_id, "name": name, "category": "framework", "scope": "occurrence",
        "guidance": f"Why {name.lower()} matters on the target.", "ordering": [], "decided": decided,
        "resolution": {"id": resolution_id, "name": resolution_id.replace("-", " ").capitalize(), "guidance": "Do the thing.",
                       "consumer_impact": "low", "phase": phase},
        "alternatives": [],
        "occurrences": [{"project": project, "file": file, "value": None, "certainty": "confirmed",
                         "lines": lines if lines is not None else
                         [{"line": 3, "value": "x", "member": "M", "type": "T", "certainty": None, "signal": None}]}],
        "impact": [],
    }


def model() -> dict:
    """Two projects in scope (the application references the library) and a unit test project left out of it."""
    items = [
        _item("legacy-project-format", "sdk-style-project", LIB, 1, LIB),
        _item("linq-to-sql-usage", "rewrite-to-dapper", LIB, 2, "src/Lib/Data.cs"),
        _item("fx47-class-library", "netstandard20-bridge", LIB, 3, LIB),
        _item("datetime-now-usage", "container-local-timezone", APP, 5, "src/App/Clock.cs"),
        _item("sensitive-config-key", "move-to-secret", APP, 5, "src/App/appsettings.json"),
        # Finding 1: decided, with an instruction, but every place is a directory query for other users (left unchanged).
        _item("directory-services-usage", "identity-provider-claims", APP, 2, "src/App/Directory.cs", decided=True, lines=[
            {"line": 83, "value": "DirectorySearcher", "member": "Find", "type": "Directory", "certainty": None,
             "signal": "DIRECTORY_SERVICES_USAGE"},
            {"line": 84, "value": "SearchResult", "member": "Find", "type": "Directory", "certainty": None,
             "signal": "DIRECTORY_SERVICES_USAGE"}]),
    ]
    # Finding 2: the clock's impact names a unit test file of the project left out, beside its own file.
    items[3]["impact"] = [
        {"project": APP, "resolution": "container-local-timezone", "action": "update", "file": "src/App/Clock.cs",
         "proposed": None, "certainty": "confirmed", "reasons": []},
        {"project": APP, "resolution": "container-local-timezone", "action": "update", "file": OLD_TEST_FILE,
         "proposed": None, "certainty": "possible", "reasons": []},
    ]
    files = [LIB, APP, "src/Lib/Data.cs", "src/App/Clock.cs", "src/App/Group.cs", "src/App/appsettings.json",
             "src/App/Directory.cs", OLD_TESTS, OLD_TEST_FILE]
    return {
        "engagement": {"id": "t-engagement", "target_framework": "net10.0", "target_platform": "Linux / OCP4",
                       "posture": "lift-and-shift"},
        "repository": {"slug": "fixture", "commit": "0123456789abcdef0123"},
        "projects": [{"path": LIB, "framework": "net472"}, {"path": APP, "framework": "net472"}],
        "current_frameworks": ["net472"], "references": {APP: [LIB]},
        "files": files, "items": items, "packages": [], "couplings": {"together": [], "depends": []}, "deltas": [],
        "outbound": [], "soap": [],
        "test_mappings": [{"source_file": "src/App/Clock.cs", "production_type": "App.Clock", "test_file": OLD_TEST_FILE,
                           "test_class": "Old.Tests.ClockTests", "test_methods": ["Now"]}],
        "scope": {"excluded": [{"path": OLD_TESTS, "name": "Old.Tests"}], "build": "in-scope.sln", "notConverted": [],
                  "decidedBy": "A Developer", "decidedAt": "2026-12-01T10:00:00", "reason": "old tests"},
        "vocabulary": {"item_ids": [i["id"] for i in items] + ["event-log-usage"],
                       "resolution_ids": [i["resolution"]["id"] for i in items] + ["event-log-to-standard-error"],
                       "signals": ["DIRECTORY_SERVICES_USAGE"], "steps": ["item-detection"]},
    }


def lookup(resolution_id, item_id=None):
    """A stand-in for the catalog: one more change the preparation did not find, with the engagement's default approach."""
    if resolution_id == "event-log-to-standard-error" and item_id in (None, "event-log-usage"):
        found = _item("event-log-usage", "event-log-to-standard-error", APP, 5, "x")
        return {**found, "occurrences": []}, None
    if resolution_id == "event-log-keep":
        return None, "this engagement's approach for Event log usage is Event log to standard error (default): another " \
                     "approach is a decision, recorded on the Decisions page, never an amendment"
    return None, "the catalog has no such approach"


AGREED = {"agreedBy": "A Developer", "reason": "the code shows it"}
VALID = [
    {"kind": "instruction", "workItem": "applying-container-local-timezone",
     "text": "Keep the clock's interface: callers in src/App/Clock.cs pass a zone name, not an offset.", **AGREED},
    {"kind": "remove-file", "workItem": "applying-move-to-secret", "file": APP, **AGREED},
    {"kind": "add-work-item", "resolution": "applying-identity-provider-claims",
     "places": [{"file": "src/App/Group.cs", "line": 12}], **AGREED},
    {"kind": "add-work-item", "resolution": "event-log-to-standard-error", "places": [{"file": "src/App/Clock.cs", "line": 40}],
     **AGREED},
    {"kind": "reorder", "move": "applying-move-to-secret", "before": "applying-container-local-timezone", **AGREED},
]
INVALID = [
    {"kind": "instruction", "workItem": "applying-container-local-timezone",
     "text": f"Also update {OLD_TEST_FILE} to the new zone.", **AGREED},                                   # out of scope
    {"kind": "add-work-item", "resolution": "applying-identity-provider-claims",
     "places": [{"file": OLD_TEST_FILE, "line": 5}], **AGREED},                                            # out of scope
    {"kind": "instruction", "workItem": "applying-rewrite-to-dapper",
     "text": "Connect with Server=db01;Database=Orders;User Id=app;Password=Sup3rS3cret!", **AGREED},       # a secret
    {"kind": "instruction", "workItem": "applying-rewrite-to-dapper",
     "text": "Treat it as datetime-now-usage does.", **AGREED},                                            # a platform id
    {"kind": "remove-file", "workItem": "applying-rewrite-to-dapper", "file": "src/App/Clock.cs", **AGREED},  # not its file
    {"kind": "add-work-item", "resolution": "event-log-keep", "places": [{"file": "src/App/Clock.cs", "line": 1}],
     **AGREED},                                                                                           # another approach
    {"kind": "reorder", "move": "applying-netstandard20-bridge", "before": "applying-rewrite-to-dapper", **AGREED},
    {"kind": "instruction", "workItem": "applying-rewrite-to-dapper", "text": "Nobody agreed this.", "reason": "x"},
]


def checked(m: dict, amendments: list[dict]) -> list[dict]:
    parsed, problems = amend.parse(amendments)
    assert problems == [], problems
    return amend.validate(m, parsed, lookup=lookup, vocabulary=m["vocabulary"])


def build_both(m: dict) -> tuple[dict, dict]:
    return (engine_inputs.build(m, None, engine=engines.COPILOT), engine_inputs.build(m, None, engine=engines.CLAUDE))


def work_item(files: dict, name: str, engine: str) -> str:
    return files[f"{paths.UPGRADE_SKILLS_DIR}/{name}.md" if engine == engines.COPILOT else claude.skill_path(name)]


class Amendments(unittest.TestCase):
    def setUp(self):
        self.m = model()
        self.outcomes = checked(self.m, VALID + INVALID)
        self.amended = amend.apply(self.m, self.outcomes, lookup)
        self.copilot, self.claude = build_both(self.amended)

    def test_each_valid_one_is_accepted_and_each_invalid_one_refused_with_its_reason(self):
        self.assertEqual([o["outcome"] for o in self.outcomes[:len(VALID)]], ["accepted"] * len(VALID), self.outcomes)
        refused = self.outcomes[len(VALID):]
        self.assertEqual([o["outcome"] for o in refused], ["refused"] * len(INVALID))
        whys = [o["why"] for o in refused]
        self.assertIn("outside the conversion's scope", whys[0])
        self.assertIn(OLD_TEST_FILE, whys[0])
        self.assertIn(f"`{OLD_TEST_FILE}` is outside the conversion's scope", whys[1])
        self.assertIn("secret check", whys[2])
        self.assertIn("self-containedness check", whys[3])
        self.assertIn("is not one of `applying-rewrite-to-dapper`'s files", whys[4])
        self.assertIn("another approach is a decision", whys[5])
        self.assertEqual(whys[6], reorder.RULE_FRAMEWORK_ONLY)
        self.assertIn("`agreedBy` names nobody", whys[7])

    def test_the_accepted_ones_change_both_engines_identically(self):
        for engine, files in ((engines.COPILOT, self.copilot), (engines.CLAUDE, self.claude)):
            clock = work_item(files, "applying-container-local-timezone", engine)
            self.assertIn("**From this conversion's review:**", clock)
            self.assertIn("callers in src/App/Clock.cs pass a zone name", clock)
            secret = work_item(files, "applying-move-to-secret", engine)
            self.assertNotIn(f"- `{APP}`", secret.split("\n## Files\n", 1)[1].split("\n## Done", 1)[0])
            claims = work_item(files, "applying-identity-provider-claims", engine)        # finding 1, fixed by a review
            self.assertIn("`src/App/Group.cs:12` (src/App/App.csproj) (added by this conversion's review)", claims)
            events = work_item(files, "applying-event-log-to-standard-error", engine)
            self.assertIn("`src/App/Clock.cs:40`", events)
        for name in ("applying-container-local-timezone", "applying-move-to-secret", "applying-identity-provider-claims",
                     "applying-event-log-to-standard-error"):
            copilot_text = work_item(self.copilot, name, engines.COPILOT).split("\n---\n", 1)[1]
            claude_text = work_item(self.claude, name, engines.CLAUDE).split("\n---\n", 1)[1]
            self.assertEqual(claude.neutral(claude_text).strip(), copilot_text.strip(), name)
        sheet = self.copilot[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"]
        self.assertEqual(claude.neutral(self.claude[f"{claude.INPUTS_DIR}/decision-sheet.md"]), sheet)
        ordering = sheet.split("## Ordering", 1)[1]
        self.assertLess(ordering.index("`applying-move-to-secret`"), ordering.index("`applying-container-local-timezone`"))

    def test_every_one_is_recorded_in_the_decision_sheet_with_who_agreed_and_why(self):
        sheet = self.copilot[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"]
        section = sheet.split("## Amendments from the review", 1)[1].split("\n## ", 1)[0]
        self.assertIn("Correct the instruction of `applying-container-local-timezone`: accepted. Agreed with A Developer. "
                      "The review's reason: the code shows it.", section)
        self.assertIn(f"Take `{APP}` out of `applying-move-to-secret`'s files: accepted.", section)
        self.assertIn("Add `applying-identity-provider-claims` at `src/App/Group.cs:12`: accepted.", section)
        self.assertIn(f"Add `applying-identity-provider-claims` at `{OLD_TEST_FILE}:5`: refused, `{OLD_TEST_FILE}` is "
                      "outside the conversion's scope.", section)
        # The record never quotes an amendment's text; a line that would name a platform id is recorded without it.
        self.assertIn("Correct the instruction of `applying-rewrite-to-dapper`: refused, secret check: connection string "
                      "(line 1)", section)
        self.assertIn("Amendment 9 (instruction): refused; the Conversion tab says why.", section)
        self.assertNotIn("Sup3rS3cret", sheet)
        self.assertIn("Move `applying-move-to-secret` before `applying-container-local-timezone`: accepted", sheet)

    def test_each_accepted_one_suggests_a_platform_fix(self):
        fixes = {(o["kind"], o.get("workItem") or o.get("resolution") or o.get("move")): o["fix"]["kind"]
                 for o in self.outcomes if o["outcome"] == "accepted"}
        self.assertEqual(fixes, {
            ("instruction", "applying-container-local-timezone"): amend.FIX_GUIDANCE,
            ("remove-file", "applying-move-to-secret"): amend.FIX_GENERATOR,
            ("add-work-item", "identity-provider-claims"): amend.FIX_CATALOG,
            ("add-work-item", "event-log-to-standard-error"): amend.FIX_CATALOG,
            ("reorder", "applying-move-to-secret"): amend.FIX_CATALOG})
        self.assertTrue(all(o.get("fix") is None for o in self.outcomes if o["outcome"] == "refused"))
        rows = [{"engagement": "e", "repository": "r", "conversion": 1, "n": o["n"], "kind": o["kind"],
                 "outcome": o["outcome"], "fixKind": (o.get("fix") or {}).get("kind")} for o in self.outcomes]
        text = amend.to_csv(rows)
        self.assertTrue(text.startswith(",".join(amend.EXPORT_COLUMNS) + "\n"))
        self.assertEqual(len(text.strip().splitlines()), len(self.outcomes) + 1)

    def test_a_file_taken_out_leaves_its_places_unchanged(self):
        m = model()
        outcomes = checked(m, [{"kind": "remove-file", "workItem": "applying-rewrite-to-dapper", "file": "src/Lib/Data.cs",
                                **AGREED}])
        self.assertEqual(outcomes[0]["outcome"], "accepted")
        copilot, _ = build_both(amend.apply(m, outcomes, lookup))
        self.assertNotIn(f"{paths.UPGRADE_SKILLS_DIR}/applying-rewrite-to-dapper.md", copilot)    # no place left
        addendum = copilot[f"{paths.PLATFORM_INPUTS_DIR}/assessment-addendum.md"]
        self.assertIn(f"{render.NO_PLACE} (`applying-rewrite-to-dapper` would apply it)", addendum)
        unresolved = copilot[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"].split("## Unresolved", 1)[1]
        self.assertIn(f"`src/Lib/Data.cs:3` |  | {amend.REMOVED_BY_REVIEW}", unresolved)

    def test_the_inputs_are_free_of_secrets_and_self_contained(self):
        # build() raises otherwise: both engines were built in setUp.
        self.assertTrue(self.copilot and self.claude)

    def test_a_form_problem_refuses_only_that_amendment_and_a_non_list_refuses_the_output(self):
        parsed, problems = amend.parse([{"kind": "rewrite", **AGREED}, "not an object"])
        self.assertEqual(problems, [])
        self.assertIn("`kind` must be one of", parsed[0]["problems"][0])
        self.assertEqual(parsed[1]["problems"], ["amendment 2 is not an object"])
        self.assertEqual(amend.parse({"kind": "instruction"})[1], ["`amendments` must be a list"])

    def test_the_review_skill_says_to_agree_each_one_first(self):
        for engine in engines.ENGINES:
            skill = render.review_skill(engine)
            self.assertIn("**Agree each\namendment with the developer before you write it**", skill)
            self.assertIn('"amendments": [', skill)


class FindingOneNoPlaceLeft(unittest.TestCase):
    """A decided approach with an instruction and places, every place left unchanged: said so, never dropped silently."""

    def test_reproduced_no_work_item_and_the_addendum_and_warning_say_why(self):
        m = model()
        copilot, claude_files = build_both(m)
        self.assertNotIn(f"{paths.UPGRADE_SKILLS_DIR}/applying-identity-provider-claims.md", copilot)
        self.assertNotIn(claude.skill_path("applying-identity-provider-claims"), claude_files)
        addendum = copilot[f"{paths.PLATFORM_INPUTS_DIR}/assessment-addendum.md"]
        row = next(line for line in addendum.splitlines() if line.startswith("| Directory services usage |"))
        # Before the fix the row named `applying-identity-provider-claims` as its instruction, a file never written.
        self.assertIn(f"{render.NO_PLACE} (`applying-identity-provider-claims` would apply it)", row)
        self.assertIn("- Directory services usage: Identity provider claims (chosen), 2 place(s) left unchanged", addendum)
        self.assertEqual(claude.neutral(claude_files[f"{claude.INPUTS_DIR}/assessment-addendum.md"]), addendum)
        sheet = copilot[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"]
        self.assertIn("`src/App/Directory.cs:83`", sheet.split("## Unresolved", 1)[1])
        warning = render.incomplete(m)
        self.assertTrue(any("Identity provider claims (chosen) applies to none of its places: all 2 are left unchanged"
                            in d for d in warning["details"]), warning)

    def test_an_identity_check_among_its_places_gives_it_a_work_item(self):
        m = model()
        m["items"][5]["occurrences"][0]["lines"].append(
            {"line": 90, "value": "IsInRole", "member": "Check", "type": "Directory", "certainty": None,
             "signal": "CURRENT_USER_IDENTITY_CHECK"})
        copilot, _ = build_both(m)
        claims = copilot[f"{paths.UPGRADE_SKILLS_DIR}/applying-identity-provider-claims.md"]
        self.assertIn("`src/App/Directory.cs:90`", claims.split("## Places", 1)[1].split("## Leave unchanged", 1)[0])
        self.assertIn("`src/App/Directory.cs:83`", claims.split("## Leave unchanged", 1)[1])
        self.assertFalse(any("applies to none of its places" in d for d in (render.incomplete(m) or {}).get("details", [])))


class FindingTwoTestFilesOutOfScope(unittest.TestCase):
    def test_reproduced_and_fixed_no_file_of_an_excluded_test_project_in_a_work_item(self):
        m = model()
        copilot, claude_files = build_both(m)
        for text in (copilot[f"{paths.UPGRADE_SKILLS_DIR}/applying-container-local-timezone.md"],
                     claude_files[claude.skill_path("applying-container-local-timezone")]):
            self.assertIn("| update | `src/App/Clock.cs` |", text)
            self.assertNotIn(OLD_TEST_FILE, text)                    # not in Files this changes, Files or Tests
        self.assertEqual([e["file"] for e in render.impact_of(m, m["items"][3])], ["src/App/Clock.cs"])
        self.assertEqual(render.tests_of(m, m["items"][3]), [])
        unscoped = copy.deepcopy(m)
        unscoped["scope"] = {"excluded": [], "build": None, "notConverted": []}
        unscoped["projects"].append({"path": OLD_TESTS, "framework": "net472"})
        self.assertEqual(len(render.impact_of(unscoped, unscoped["items"][3])), 2)   # in scope, it is listed


WEB_CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <connectionStrings>
    <add name="OrdersConnectionString" connectionString="Server=db01;Database=Orders;User Id=app;Password=Sup3rS3cret!"
         providerName="System.Data.SqlClient" />
  </connectionStrings>
  <appSettings>
    <add key="RequestTimeoutSeconds" value="120000" />
    <add key="ApiToken" value="tok-9f8e7d6c5b4a" />
  </appSettings>
</configuration>
"""


class ExternalOutputSecrets(unittest.TestCase):
    # What a stand-in external preparation writes: a provider name and a timeout copied from configuration (allowed),
    # and the connection string itself (a secret).
    OUTPUT = {"notes.md": "The orders database is reached through System.Data.SqlClient with a timeout of 120000.\n"
                          "Its connection: Server=db01;Database=Orders;User Id=app;Password=Sup3rS3cret!\n"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "src" / "App").mkdir(parents=True)
        (self.root / "src" / "App" / "Web.config").write_text(WEB_CONFIG, encoding="utf-8")
        self.output = {".conversion-stages/external/output/notes.md":
                       "The orders database is reached through System.Data.SqlClient with a timeout of 120000.\n"
                       "Its connection: Server=db01;Database=Orders;User Id=app;Password=Sup3rS3cret!\n"}

    def test_a_provider_name_and_a_timeout_are_not_secrets(self):
        keys = {v["key"] for v in secrets.repository_values(self.root)}
        self.assertIn("OrdersConnectionString@connectionString", keys)
        self.assertIn("ApiToken@value", keys)
        self.assertNotIn("OrdersConnectionString@providerName", keys)
        self.assertNotIn("RequestTimeoutSeconds@value", keys)

    def test_refused_only_for_the_connection_string_then_redacted_and_kept(self):
        found = secrets.check(self.output, self.root)
        self.assertTrue(found)
        self.assertEqual({f["check"] for f in found}, {"connection string", "sensitive key with a value", "repository value"})
        self.assertTrue(all("providerName" not in f["detail"] for f in found))
        self.assertEqual({f["detail"] for f in found if f["check"] == "repository value"},
                         {"the value of OrdersConnectionString@connectionString in src/App/Web.config"} |
                         {f["detail"] for f in found if f["check"] == "repository value" and "Password" in f["detail"]})
        redacted, done = secrets.redact_output(self.output, self.root)
        text = redacted[".conversion-stages/external/output/notes.md"]
        self.assertIn("System.Data.SqlClient with a timeout of 120000", text)          # kept: not secrets
        self.assertIn("Its connection: [not copied: src/App/Web.config, OrdersConnectionString@connectionString, line 4]",
                      text)
        self.assertNotIn("Sup3rS3cret", text)
        self.assertEqual(secrets.check(redacted, self.root), [])                        # checked again: clean
        self.assertEqual([(d["line"], d["check"]) for d in done], [(2, "repository value")])
        self.assertTrue(all("Sup3rS3cret" not in str(d) for d in done))

    def test_a_secret_the_repository_does_not_hold_is_named_by_the_output_itself(self):
        out = {"o/notes.md": "first line\napi_key = abcdef123456\n"}
        redacted, done = secrets.redact_output(out, self.root)
        self.assertEqual(redacted["o/notes.md"], "first line\n[not copied: o/notes.md, sensitive key with a value, line 2]\n")
        self.assertEqual(secrets.check(redacted, self.root), [])
        self.assertEqual(done[0]["replacedBy"], "[not copied: o/notes.md, sensitive key with a value, line 2]")


if __name__ == "__main__":
    unittest.main()
