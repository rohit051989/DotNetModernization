"""The React / npm conversion inputs (app.engine.inputs.stack), from a built model, with no database: both engines get the
same content, the commands are npm's, nothing is .NET's, and the self-containedness check passes. Rule 20: parity."""
import unittest

from app.engine import engines, paths
from app.engine.inputs import claude, render as rendering, selfcontained, stack


def item(item_id="react-class-components", resolution="class-to-function", guidance="Rewrite each class component as a function component with hooks.",
         places=(("web/package.json", "web/src/App.tsx", "App", 12),), decided=False, phase=4):
    return {"id": item_id, "name": "Class components", "category": "framework", "scope": "occurrence", "guidance": "Class components are the legacy form.",
            "ordering": [], "decided": decided,
            "resolution": {"id": resolution, "name": "Convert to function components", "guidance": guidance, "phase": phase,
                           "consumer_impact": "none", "container_ready": True},
            "alternatives": [{"id": "keep", "name": "Keep", "default": False}],
            "occurrences": [{"project": p, "file": f, "value": v, "certainty": "confirmed", "lines": [{"line": n, "value": v}]}
                            for p, f, v, n in places], "impact": []}


def model(items=None, projects=("web/package.json",)):
    return {"techStack": "npm", "files": ["package.json", "web/package.json", "web/src/App.tsx"], "vault_delivery": [],
            "test_mappings": [], "engagement": {"id": "client-a", "target_framework": "Node 22", "target_platform": None,
                                                 "posture": "lift-and-shift", "conventions": None},
            "repository": {"slug": "shop", "commit": "abcdef1234567890"},
            "projects": [{"path": p, "framework": None, "format": "typescript", "packages_config": False} for p in projects],
            "items": [item()] if items is None else items, "packages": [], "scope": {"excluded": [], "build": None, "notConverted": []},
            "vocabulary": {"item_ids": ["react-class-components"], "resolution_ids": ["class-to-function"], "signals": [], "steps": []}}


class Commands(unittest.TestCase):
    def test_root_project_and_subfolder_projects(self):
        self.assertEqual(rendering.commands(model(projects=("package.json",)))["test"], "npm test")
        c = rendering.commands(model(projects=("web/package.json", "admin/package.json")))
        self.assertEqual(c["build"], "npm --prefix admin run build ; npm --prefix web run build")
        self.assertIsNone(c["solution"])


class WorkItems(unittest.TestCase):
    def test_an_item_without_guidance_is_not_a_work_item_and_is_listed(self):
        m = model([item(), item("react-enzyme-tests", "to-rtl", guidance="")])
        self.assertEqual([w["item"]["id"] for w in rendering.work_items(m)], ["react-class-components"])
        self.assertEqual([g["item"] for g in rendering.without_guidance(m)], ["react-enzyme-tests"])

    def test_ordered_by_phase_and_follows_on_the_same_project(self):
        m = model([item("b-item", "b-res", phase=5), item("a-item", "a-res", phase=2)])
        plan = rendering.work_items(m)
        self.assertEqual([w["item"]["id"] for w in plan], ["a-item", "b-item"])
        self.assertEqual(plan[1]["follows"][0]["name"], "applying-a-res")


class BothEngines(unittest.TestCase):
    def setUp(self):
        self.m = model()
        self.copilot = rendering.render(self.m, engines.COPILOT)
        self.claude = rendering.render(self.m, engines.CLAUDE)

    def test_files_of_each_engine(self):
        self.assertIn(f"{paths.UPGRADE_SKILLS_DIR}/applying-class-to-function.md", self.copilot)
        self.assertIn(paths.COPILOT_INSTRUCTIONS, self.copilot)
        self.assertIn(".claude/skills/applying-class-to-function/SKILL.md", self.claude)
        self.assertIn(".claude/CLAUDE.md", self.claude)
        self.assertIn(".claude/settings.json", self.claude)
        # No .NET helper agents or assessment addendum for another stack.
        self.assertFalse([p for p in self.claude if p.startswith(".claude/agents/") or p.endswith("assessment-addendum.md")])

    def test_parity_of_the_work_item_body(self):
        copilot = self.copilot[f"{paths.UPGRADE_SKILLS_DIR}/applying-class-to-function.md"]
        skill = self.claude[".claude/skills/applying-class-to-function/SKILL.md"]
        self.assertEqual(claude.neutral(claude._strip_frontmatter(skill)), claude._strip_frontmatter(copilot))

    def test_commands_and_places_are_in_both(self):
        for files in (self.copilot, self.claude):
            text = "\n".join(files.values())
            self.assertIn("npm --prefix web run build", text)
            self.assertIn("`web/src/App.tsx:12`", text)
            self.assertNotIn("dotnet", text.lower())
            self.assertNotIn(".sln", text)

    def test_nothing_refused_by_the_self_containedness_check(self):
        for files in (self.copilot, self.claude):
            self.assertEqual(selfcontained.check(files, self.m["vocabulary"], None), [])

    def test_decision_sheet_marks_default_and_decided(self):
        sheet = self.copilot[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"]
        self.assertIn("default", sheet.lower())
        decided = rendering.render(model([item(decided=True)]), engines.COPILOT)[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"]
        self.assertIn("chosen", decided.lower())

    def test_render_is_deterministic(self):
        self.assertEqual(rendering.render(self.m, engines.CLAUDE), self.claude)


class Scope(unittest.TestCase):
    """A project left out of the scope (app.scope) is named in both engines' instructions and denied to Claude Code."""
    def setUp(self):
        self.m = model(projects=("web/package.json",))
        self.m["scope"] = {"excluded": [{"path": "admin/package.json", "name": "admin"}], "build": None, "notConverted": []}

    def test_both_engines_name_the_project_left_out(self):
        for engine in (engines.COPILOT, engines.CLAUDE):
            text = "\n".join(rendering.render(self.m, engine).values())
            self.assertIn("outside this conversion's scope", text)
            self.assertIn("`admin/package.json`", text)

    def test_nothing_about_scope_when_nothing_is_left_out(self):
        text = "\n".join(rendering.render(model(), engines.COPILOT).values())
        self.assertNotIn("outside this conversion's scope", text)

    def test_claude_code_may_not_edit_the_excluded_folder(self):
        self.assertEqual(claude.excluded_edit_rules(self.m), ["Edit(/admin/**)"])


if __name__ == "__main__":
    unittest.main()


class LongPlacesList(unittest.TestCase):
    def test_every_place_reaches_a_file_both_engines_point_to(self):
        places = tuple(("web/package.json", f"web/src/C{n:03d}.tsx", "App", n + 1) for n in range(230))
        m = model([item(places=places)])
        copilot = rendering.render(m, engines.COPILOT)
        claude_files = rendering.render(m, engines.CLAUDE)
        every = f"{paths.PLATFORM_INPUTS_DIR}/places/applying-class-to-function.md"
        text = copilot[f"{paths.UPGRADE_SKILLS_DIR}/applying-class-to-function.md"]
        self.assertIn(f"- ... and 30 more of the same kind: every place is in `{every}`.", text)
        self.assertEqual(copilot[every].count("- `web/src/C"), 230)
        self.assertEqual(claude.neutral(claude_files[f"{claude.INPUTS_DIR}/places/applying-class-to-function.md"]),
                         copilot[every])
        self.assertEqual(selfcontained.check(copilot, m["vocabulary"]), [])
