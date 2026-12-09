"""The npm pack's impact hook (impact.py): the rule engine, the work items' seeds, the computed resolutions and the rollup.
Pure, no database and no Node: the analyzer's modules are written here as it gives them."""
import importlib.util
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(f"npm_pack_{name}_under_test", PACK / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


impact, tests_hook = load("impact"), load("tests")
PROJECTS = [("p1", "package.json")]


def module(path, imports=(), computed=()):
    return {"source_path": path, "imports": [{"specifier": s, "kind": "import", "line_start": 1} for s in imports],
            "computed_loads": [{"kind": "dynamic", "line_start": 9} for _ in computed]}


MODULES = [
    module("src/index.js", ["react-dom/client", "./App"]),
    module("src/App.js", ["react", "./components/Counter", "./components/Table"]),
    module("src/components/Counter.js", ["react", "prop-types"]),
    module("src/components/Table.js", ["react", "@reduxjs/toolkit/query"]),
    module("src/components/Counter.test.js", ["./Counter", "enzyme"]),
    module("src/routes.js", ["./App"], computed=[1]),
]
FILES = {"package.json", "package-lock.json", "public/index.html", ".env", ".env.production", "craco.config.js", "src/setupTests.js",
         "web.config", "src/index.js", "src/App.js", "src/components/Counter.js"}
INDEX = impact.build_index(MODULES, PROJECTS, {"package.json": None}, tests_hook)
PROJECT = {"path": "package.json", "folder": ""}


def ctx(files=FILES, tests=None, lock_file="package-lock.json"):
    return {"index": INDEX, "files": set(files), "tests": tests or {}, "lock_file": lock_file}


def seed(*paths, values=()):
    return [{"path": p, "values": list(values)} for p in paths]


def select(rule_id="impl", action="rewrite", **extra):
    return {"id": rule_id, "from": "seed", "select": "self", "action": action, "reason": f"{rule_id} reason", **extra}


def traverse(rule_id, source, primitive, action, **extra):
    return {"id": rule_id, "from": source, "traverse": primitive, "action": action, "reason": f"{rule_id} reason", **extra}


def create(rule_id, for_each, path, description="A new file"):
    return {"id": rule_id, "create": description, "for_each": for_each, "proposed_path": path, "action": "create"}


def entries(result):
    return {(e["file_path"] or "create:" + e["proposed_path"]): e for e in result["entries"]}


class CodeIndexTests(unittest.TestCase):
    def test_package_names(self):
        for specifier, name in (("react", "react"), ("react-dom/client", "react-dom"), ("@reduxjs/toolkit/query", "@reduxjs/toolkit"),
                                ("@scope", "@scope"), ("./App", None), ("../x", None), ("/abs", None)):
            self.assertEqual(impact.package_name(specifier), name, specifier)

    def test_relative_imports_resolve_to_files_and_packages_stay_packages(self):
        self.assertEqual(INDEX["importers"]["src/App.js"], ["src/index.js", "src/routes.js"])
        self.assertEqual(INDEX["importers"]["src/components/Counter.js"], ["src/App.js", "src/components/Counter.test.js"])
        self.assertEqual(INDEX["packages"]["src/index.js"], {"react-dom/client"})  # './App' is a file, not a package
        self.assertTrue(impact.imports_package({"react-dom/client"}, "react-dom"))
        self.assertFalse(impact.imports_package({"react-dom-extras"}, "react-dom"))

    def test_a_file_loading_by_a_computed_path_is_remembered(self):
        self.assertEqual(INDEX["computed"], {"src/routes.js": [9]})


class EvaluateTests(unittest.TestCase):
    def test_self_is_the_seed_files_and_the_extension_filter_picks_among_them(self):
        found = impact.evaluate([select(filter={"extension": ".js"})], seed("src/App.js", "web.config"), PROJECT, ctx())
        self.assertEqual(list(entries(found)), ["src/App.js"])
        self.assertEqual(found["entries"][0]["paths"], ["src/App.js"])

    def test_importing_files_follow_imports_and_chain_seed_last(self):
        rules = [select("impl", "rewrite"), traverse("users", "impl", "importing_files", "review"),
                 traverse("users-of-users", "users", "importing_files", "review")]
        result = entries(impact.evaluate(rules, seed("src/components/Counter.js"), PROJECT, ctx()))
        self.assertEqual(set(result), {"src/components/Counter.js", "src/App.js", "src/components/Counter.test.js", "src/index.js", "src/routes.js"})
        self.assertEqual(result["src/index.js"]["paths"], ["src/index.js ← imports src/App.js ← imports src/components/Counter.js"])
        self.assertEqual(result["src/App.js"]["certainty"], "confirmed")

    def test_package_importers_by_name_and_by_the_occurrences_values(self):
        by_name = impact.evaluate([traverse("c", "seed", "package_importers", "update", package="react-dom")], seed("package.json"), PROJECT, ctx())
        self.assertEqual(list(entries(by_name)), ["src/index.js"])
        self.assertEqual(by_name["entries"][0]["paths"], ["src/index.js ← imports the package react-dom"])
        by_value = impact.evaluate([traverse("c", "seed", "package_importers", "update", package="{value}")],
                                   seed("package.json", values=["prop-types", "@reduxjs/toolkit"]), PROJECT, ctx())
        self.assertEqual(sorted(entries(by_value)), ["src/components/Counter.js", "src/components/Table.js"])

    def test_manifest_lock_file_and_project_files(self):
        rules = [traverse("manifest", "seed", "package_manifest", "update"), traverse("lock", "manifest", "lock_file", "update"),
                 traverse("html", "seed", "project_files", "delete", pattern="public/index.html"),
                 traverse("env", "seed", "project_files", "update", pattern=".env*"),
                 traverse("none", "seed", "project_files", "update", pattern="vite.config.*")]
        result = entries(impact.evaluate(rules, seed("src/App.js"), PROJECT, ctx()))
        self.assertEqual(sorted(result), sorted(["package-lock.json", "package.json", "public/index.html", ".env", ".env.production"]))
        self.assertEqual(result["public/index.html"]["action"], "delete")

    def test_project_files_are_found_inside_the_project_folder_only(self):
        nested = {"path": "web/package.json", "folder": "web"}
        files = {"web/package.json", "web/package-lock.json", "web/.env", "other/.env", "web/src/setupTests.js"}
        rules = [traverse("manifest", "seed", "package_manifest", "update"), traverse("lock", "manifest", "lock_file", "update"),
                 traverse("env", "seed", "project_files", "update", pattern=".env*"),
                 traverse("setup", "seed", "project_files", "review", pattern="src/setupTests.*")]
        result = entries(impact.evaluate(rules, seed("web/src/App.js"), nested, ctx(files, lock_file="web/package-lock.json")))
        self.assertEqual(sorted(result), ["web/.env", "web/package-lock.json", "web/package.json", "web/src/setupTests.js"])

    def test_a_workspace_package_s_lock_file_is_the_one_at_the_workspace_root(self):
        nested = {"path": "packages/web/package.json", "folder": "packages/web"}
        rules = [traverse("manifest", "seed", "package_manifest", "update"), traverse("lock", "manifest", "lock_file", "update")]
        result = entries(impact.evaluate(rules, seed("packages/web/src/App.js"), nested,
                                         ctx({"packages/web/package.json"}, lock_file="package-lock.json")))
        self.assertEqual(sorted(result), ["package-lock.json", "packages/web/package.json"])
        self.assertIn("the workspace's lock file", str(result["package-lock.json"]))

    def test_a_project_files_pattern_matches_case_exactly_on_every_machine(self):
        rules = [traverse("cfg", "seed", "project_files", "update", pattern="Craco.config.*")]
        self.assertNotIn("craco.config.js", entries(impact.evaluate(rules, seed("src/App.js"), PROJECT, ctx())))

    def test_tests_are_confirmed_from_0_8_and_possible_below(self):
        mapped = {"src/components/Counter.js": [("src/components/Counter.test.js", 0.95), ("src/Counter.spec.js", 0.3)]}
        result = entries(impact.evaluate([select(), traverse("tests", "impl", "referencing_tests", "update")],
                                         seed("src/components/Counter.js"), PROJECT, ctx(tests=mapped)))
        self.assertEqual(result["src/components/Counter.test.js"]["certainty"], "confirmed")
        self.assertEqual(result["src/Counter.spec.js"]["certainty"], "possible")
        self.assertEqual(result["src/Counter.spec.js"]["paths"], ["src/Counter.spec.js ← tests src/components/Counter.js"])

    def test_one_entry_per_file_the_strongest_action_and_every_reason(self):
        rules = [select("a", "update"), traverse("b", "a", "package_manifest", "review"),
                 {"id": "c", "from": "seed", "select": "self", "action": "delete", "reason": "gone"}]
        result = entries(impact.evaluate(rules, seed("src/App.js"), PROJECT, ctx()))
        entry = result["src/App.js"]
        self.assertEqual((entry["action"], [r["ruleId"] for r in entry["reasons"]]), ("delete", ["a", "c"]))
        self.assertEqual(entry["reasons"][1], {"ruleId": "c", "action": "delete", "reason": "gone"})
        self.assertEqual(sum(1 for e in impact.evaluate(rules, seed("src/App.js"), PROJECT, ctx())["entries"] if e["file_path"] == "src/App.js"), 1)

    def test_create_once_per_project_proposes_a_path_and_an_existing_file_is_an_update(self):
        rules = [traverse("manifest", "seed", "package_manifest", "update"),
                 create("vite", "manifest", "{project.dir}/vite.config.js", "Vite configuration"),
                 create("html", "manifest", "{project.dir}/index.html", "Entry HTML")]
        result = entries(impact.evaluate(rules, seed("src/App.js", "src/index.js"), PROJECT, ctx(FILES | {"index.html"})))
        self.assertEqual((result["create:vite.config.js"]["action"], result["create:vite.config.js"]["description"]), ("create", "Vite configuration"))
        self.assertIsNone(result["create:vite.config.js"]["file_path"])
        self.assertEqual(result["index.html"]["action"], "update")
        self.assertIn("already exists", result["index.html"]["details"][0])
        self.assertNotIn("create:index.html", result)

    def test_create_in_a_nested_project_and_per_file_placeholders(self):
        nested = {"path": "web/package.json", "folder": "web"}
        rules = [select("impl", "rewrite"), create("story", "impl", "{file.dir}/{file.stem}.stories.js", "A story"),
                 traverse("manifest", "seed", "package_manifest", "update"), create("cfg", "manifest", "{project.dir}/tsconfig.json")]
        result = entries(impact.evaluate(rules, seed("web/src/A.js", "web/src/B.js"), nested, ctx({"web/package.json"})))
        self.assertEqual(sorted(k for k in result if k.startswith("create:")),
                         ["create:web/src/A.stories.js", "create:web/src/B.stories.js", "create:web/tsconfig.json"])

    def test_known_limits_for_a_primitive_this_stack_cannot_evaluate_and_for_computed_loads(self):
        rules = [select("impl", "update"), traverse("svc", "impl", "convention_files", "delete", kind="svc"),
                 traverse("calls", "impl", "client_call_sites", "update")]
        result = impact.evaluate(rules, seed("src/routes.js"), PROJECT, ctx())
        self.assertEqual(len(result["known_limits"]), 2)
        self.assertTrue(any("convention_files" in limit for limit in result["known_limits"]))
        self.assertTrue(any("src/routes.js loads code by a path computed at run time" in limit for limit in result["known_limits"]))
        self.assertEqual(list(entries(result)), ["src/routes.js"])  # client_call_sites is left to the estate step, silently

    def test_a_rule_set_that_reaches_nothing_still_lists_the_evidence(self):
        result = impact.evaluate([traverse("tests", "seed", "referencing_tests", "update")], seed("src/App.js"), PROJECT, ctx())
        self.assertEqual([(e["file_path"], e["action"]) for e in result["entries"]], [("src/App.js", "update")])
        self.assertIn("reached no file", result["known_limits"][0])

    def test_the_default_rule_is_the_evidence_files(self):
        result = impact.evaluate(impact.DEFAULT_RULES, seed("src/App.js", "package.json"), PROJECT, ctx())
        self.assertEqual([(e["file_path"], e["action"], e["reasons"][0]["ruleId"]) for e in result["entries"]],
                         [("package.json", "update", "evidence"), ("src/App.js", "update", "evidence")])

    def test_the_figures(self):
        rules = [select("impl", "rewrite"), traverse("m", "impl", "package_manifest", "review"),
                 traverse("t", "impl", "referencing_tests", "update"), create("c", "m", "{project.dir}/vite.config.js")]
        result = impact.evaluate(rules, seed("src/App.js"), PROJECT, ctx(tests={"src/App.js": [("src/App.test.js", 0.3)]}))
        self.assertEqual(impact.counts_of(result["entries"]), {"update": 1, "rewrite": 1, "delete": 0, "create": 1, "review": 1})
        self.assertEqual(impact.summary_of(result["entries"]),
                         {"changed": 2, "created": 1, "to_review": 1, "confirmed": 3, "possible": 1})


class SeedsTests(unittest.TestCase):
    def test_seeds_are_the_found_files_the_evidence_paths_and_the_values(self):
        rows = [("react-class-components", "package.json", "src/App.js", [{"value": "App", "signal_name": "S"}]),
                ("react-class-components", "package.json", "src/B.js", [{"value": "B"}]),
                ("react-cra-to-vite", "package.json", None, [{"value": "2.1.8", "source_path": "package.json", "repository_level": False}]),
                ("react-spa-on-iis-host", "package.json", None, [{"value": "iis", "source_path": "web.config", "repository_level": False}]),
                ("react-version-upgrade", "package.json", None, [{"value": "16.2.0", "source_path": "x.json", "repository_level": True}])]
        seeds = impact.seeds_of(rows)
        self.assertEqual(seeds[("react-class-components", "package.json")],
                         [{"path": "src/App.js", "values": ["App"]}, {"path": "src/B.js", "values": ["B"]}])
        self.assertEqual(seeds[("react-cra-to-vite", "package.json")], [{"path": "package.json", "values": ["2.1.8"]}])
        self.assertEqual(seeds[("react-spa-on-iis-host", "package.json")], [{"path": "web.config", "values": ["iis"]}])
        # Repository-level evidence is no seed: the project's package.json stands in, so the item has at least its evidence.
        self.assertEqual(seeds[("react-version-upgrade", "package.json")], [{"path": "package.json", "values": ["16.2.0"]}])


class ResolutionTests(unittest.TestCase):
    RESOLUTIONS = [{"id": "a", "is_default": False, "consumer_impact": "high"}, {"id": "b", "is_default": True, "consumer_impact": "low"},
                   {"id": "c", "is_default": False, "consumer_impact": "none"}]

    def test_the_default_always_and_the_chosen_one_when_decided(self):
        self.assertEqual([(r["id"], roles) for r, roles in impact.computed_resolutions(self.RESOLUTIONS, None)], [("b", ["default"])])
        self.assertEqual([(r["id"], roles) for r, roles in impact.computed_resolutions(self.RESOLUTIONS, "a")],
                         [("b", ["default"]), ("a", ["chosen"])])
        self.assertEqual([(r["id"], roles) for r, roles in impact.computed_resolutions(self.RESOLUTIONS, "b")], [("b", ["default", "chosen"])])

    def test_with_no_default_the_lowest_consumer_impact_stands_in_as_presumptive(self):
        none = [dict(r, is_default=False) for r in self.RESOLUTIONS]
        self.assertEqual([(r["id"], roles) for r, roles in impact.computed_resolutions(none, None)], [("c", ["presumptive"])])


class RollupTests(unittest.TestCase):
    def test_hotspots_and_conflicts(self):
        def item(i, action, project="package.json", source="structural"):
            return {"itemId": i, "projectPath": project, "resolutionId": "r", "action": action, "source": source, "ruleIds": ["x"]}
        files = impact.rollup([("src/a.js", item("one", "delete")), ("src/a.js", item("two", "update")), ("src/b.js", item("one", "update")),
                               ("src/b.js", item("two", "update")), ("src/b.js", item("three", "review")),
                               ("create:vite.config.js", item("one", "create")), ("create:vite.config.js", item("two", "create"))])
        by_key = {f["fileKey"]: f for f in files}
        self.assertEqual([c["kind"] for c in by_key["src/a.js"]["conflicts"]], ["delete_with_change"])
        self.assertTrue(by_key["src/b.js"]["hotspot"])
        self.assertEqual(by_key["src/b.js"]["conflicts"], [])  # update with update is ordering, not conflict
        self.assertEqual([c["kind"] for c in by_key["create:vite.config.js"]["conflicts"]], ["create_same_path"])


if __name__ == "__main__":
    unittest.main()
