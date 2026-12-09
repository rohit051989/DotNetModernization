"""The npm pack's dependency graph (techstacks/npm/hierarchy_graph.py): pure, no database, no files."""
import importlib.util
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"npm_pack_{name}", PACK / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


graph = load("hierarchy_graph")


def project(path="package.json", name="web", framework="react", packages=(), scripts=(), workspace=False, lock=None, lines=None):
    declared = [{"package_name": n, "version_raw": v, "declaration_source": "dependencies", "is_malformed": False}
                for n, v in packages]
    parsed = {"name": name, "relative_path": path, "framework": framework, "packages": declared,
              "scripts": list(scripts), "is_workspace_root": workspace}
    return {"project_id": f"id-{name}", "parsed": parsed, "lock": lock, "lines": lines or {}}


def lock(installed, edges):
    return {"kind": "npm", "path": "package-lock.json", "installed": installed, "edges": edges}


class GraphTests(unittest.TestCase):
    def ids(self, built, key="nodes"):
        return [n["node_id"] for n in built[key]]

    def test_a_project_declares_packages_and_the_lock_file_adds_their_dependencies(self):
        built = graph.build([project(packages=[("react", "^17.0.2"), ("enzyme", "3.11.0")], lock=lock(
            {"react": "17.0.2", "scheduler": "0.20.2", "enzyme": "3.11.0"}, [("react", "scheduler")]))])

        self.assertEqual(self.ids(built), ["package:enzyme@3.11.0", "package:react@17.0.2", "package:scheduler@0.20.2",
                                           "project:package.json"])
        self.assertEqual([n["node_id"] for n in built["nodes"] if n["is_root"]], ["project:package.json"])
        self.assertEqual([(e["from_node"], e["to_node"], e["kind"], e["resolution"]) for e in built["edges"]], [
            ("package:react@17.0.2", "package:scheduler@0.20.2", "package_dependency", "lockfile"),
            ("project:package.json", "package:enzyme@3.11.0", "package_reference", "declared"),
            ("project:package.json", "package:react@17.0.2", "package_reference", "declared")])
        by_id = {n["node_id"]: n for n in built["nodes"]}
        self.assertFalse(by_id["package:react@17.0.2"]["detail"]["package"]["transitive"])
        self.assertTrue(by_id["package:scheduler@0.20.2"]["detail"]["package"]["transitive"])
        self.assertEqual(by_id["project:package.json"]["detail"]["project"]["kind"], "application")
        self.assertEqual(by_id["project:package.json"]["project_id"], "id-web")

    def test_a_declared_edge_carries_the_range_as_written_and_the_line_in_package_json(self):
        built = graph.build([project(packages=[("react", "^17.0.2")], lines={"react": 7},
                                     lock=lock({"react": "17.0.2"}, []))])

        declared = next(e for e in built["edges"] if e["kind"] == "package_reference")
        self.assertEqual(declared["detail"]["versionRequested"], "^17.0.2")
        self.assertEqual(declared["detail"]["declaredAt"], {"filePath": "package.json", "line": 7})

    def test_a_declared_package_the_lock_file_does_not_hold_is_a_node_that_was_not_checked(self):
        built = graph.build([project(packages=[("left-pad", "1.3.0")])])

        node = next(n for n in built["nodes"] if n["node_type"] == "package")
        self.assertEqual((node["node_id"], node["status"]), ("package:left-pad@unresolved", "not_checked"))
        self.assertIn("installed version is not known", node["detail"]["notCheckedReason"])
        self.assertTrue(any("no lock file" in w for w in built["warnings"]))

    def test_a_dependency_missing_from_the_lock_file_is_left_out(self):
        built = graph.build([project(packages=[("a", "1.0.0")], lock=lock({"a": "1.0.0"}, [("a", "fsevents")]))])

        self.assertEqual(self.ids(built), ["package:a@1.0.0", "project:package.json"])

    def test_a_cycle_is_recorded_and_not_followed(self):
        built = graph.build([project(packages=[("a", "1.0.0")], lock=lock(
            {"a": "1.0.0", "b": "2.0.0"}, [("a", "b"), ("b", "a")]))])

        cycle = [e for e in built["edges"] if e["closes_cycle"]]
        self.assertEqual([(e["from_node"], e["to_node"]) for e in cycle], [("package:b@2.0.0", "package:a@1.0.0")])
        self.assertEqual(len(built["nodes"]), 3)

    def test_a_package_two_projects_share_is_one_node_with_the_worse_findings(self):
        worse = {"outcome": "upgrade_breaking", "outcome_reason": "a major release", "recommended_version": "18.2.0", "deprecated": False}
        better = {"outcome": "current", "outcome_reason": None, "recommended_version": None, "deprecated": True}
        both = lock({"react": "17.0.2"}, [])
        built = graph.build(
            [project("a/package.json", "a", packages=[("react", "17.0.2")], lock=both),
             project("b/package.json", "b", packages=[("react", "17.0.2")], lock=both)],
            {("a/package.json", "react"): worse, ("b/package.json", "react"): better})

        nodes = [n for n in built["nodes"] if n["node_id"] == "package:react@17.0.2"]
        self.assertEqual(len(nodes), 1)
        findings = nodes[0]["detail"]["package"]["findings"]
        self.assertEqual((findings["outcome"], findings["outdated"], findings["deprecated"], findings["vulnerable"]),
                         ("upgrade_breaking", True, True, False))
        self.assertEqual(findings["recommendedVersion"], "18.2.0")

    def test_a_workspace_package_is_a_project_reference_not_a_package_node(self):
        built = graph.build([
            project("package.json", "root", framework=None, workspace=True, lock=lock({}, [])),
            project("packages/ui/package.json", "ui", framework=None, scripts=["build"], lock=lock({}, [])),
            project("packages/web/package.json", "web", packages=[("ui", "workspace:*"), ("react", "18.2.0")],
                    lock=lock({"react": "18.2.0"}, []))])

        references = [(e["from_node"], e["to_node"]) for e in built["edges"] if e["kind"] == "project_reference"]
        self.assertEqual(references, [("project:packages/web/package.json", "project:packages/ui/package.json")])
        self.assertNotIn("package:ui@unresolved", self.ids(built))
        kinds = {n["name"]: n["detail"]["project"]["kind"] for n in built["nodes"] if n["node_type"] == "project"}
        self.assertEqual(kinds, {"root": "other", "ui": "application", "web": "application"})

    def test_project_kinds(self):
        self.assertEqual(graph.project_kind({"framework": "react", "scripts": []})[0], "application")
        self.assertEqual(graph.project_kind({"framework": None, "scripts": ["dev"]})[0], "application")
        self.assertEqual(graph.project_kind({"framework": None, "scripts": ["lint"]})[0], "library")
        self.assertEqual(graph.project_kind({"framework": None, "scripts": [], "is_workspace_root": True})[0], "other")

    def test_the_package_limit_stops_the_graph_and_says_so(self):
        names = [f"p{i}" for i in range(10)]
        built = graph.build([project(packages=[("p0", "1.0.0")], lock=lock(
            {n: "1.0.0" for n in names}, [(names[i], names[i + 1]) for i in range(9)]))], max_packages=4)

        self.assertEqual(sum(1 for n in built["nodes"] if n["node_type"] == "package"), 4)
        self.assertTrue(any("limit of 4 packages" in w for w in built["warnings"]))

    def test_a_long_chain_does_not_overflow_the_stack(self):
        names = [f"p{i}" for i in range(3000)]
        built = graph.build([project(packages=[("p0", "1.0.0")], lock=lock(
            {n: "1.0.0" for n in names}, [(names[i], names[i + 1]) for i in range(2999)]))], max_packages=5000)

        self.assertEqual(sum(1 for n in built["nodes"] if n["node_type"] == "package"), 3000)

    def test_the_same_input_gives_the_same_graph(self):
        def make():
            return graph.build([project(packages=[("b", "1"), ("a", "2")], lock=lock(
                {"a": "2.0.0", "b": "1.0.0", "c": "3.0.0"}, [("b", "c"), ("a", "c")]))])
        self.assertEqual(make(), make())

    def test_declaration_lines_name_the_line_of_each_declared_package(self):
        text = ('{\n  "name": "web",\n  "dependencies": {\n    "react": "17.0.2",\n    "redux": "4.0.0"\n  },\n'
                '  "devDependencies": {\n    "enzyme": "3.11.0"\n  }\n}\n')
        self.assertEqual(graph.declaration_lines(text), {"react": 4, "redux": 5, "enzyme": 8})

    def test_a_section_on_one_line_closes_on_that_line(self):
        text = ('{\n  "dependencies": {},\n  "scripts": {\n    "start": "react-scripts start"\n  },\n'
                '  "devDependencies": { "jest": "29.0.0" },\n  "engines": {\n    "node": ">=18"\n  }\n}\n')
        self.assertEqual(graph.declaration_lines(text), {"jest": 6})


if __name__ == "__main__":
    unittest.main()
