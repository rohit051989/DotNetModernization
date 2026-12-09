"""The npm pack's dependency assessment, in parts: semver distance, lock files, the registry client (against a local
server, never the network) and the assessment itself."""
import http.server
import importlib.util
import json
import tempfile
import threading
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"npm_pack_{name}", PACK / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


semver, lockfile, npm_registry, assess, discovery = (load(n) for n in ("semver", "lockfile", "npm_registry", "assess", "discovery"))
SHIPPED = json.loads((PACK / "deprecated-packages.json").read_text(encoding="utf-8-sig"))["packages"]


def write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class SemverTests(unittest.TestCase):
    def test_a_range_is_read_as_the_lowest_version_it_names(self):
        for text, expected in (("17.0.2", (17, 0, 2, None)), ("^17.0.2", (17, 0, 2, None)), ("~4.1", (4, 1, 0, None)),
                               (">=3 <5", (3, 0, 0, None)), ("v2", (2, 0, 0, None)), ("1.2.3-beta.1", (1, 2, 3, "beta.1"))):
            self.assertEqual(semver.parse(text), expected, text)

    def test_what_is_not_a_version_is_none(self):
        for text in (None, "", "latest", "workspace:*", "github:acme/lib", "https://x/y.tgz"):
            self.assertIsNone(semver.parse(text), text)

    def test_distance(self):
        self.assertEqual([semver.distance(a, b) for a, b in (("1.2.3", "1.2.3"), ("1.2.4", "1.2.3"), ("1.2.3", "1.2.9"),
                                                            ("1.2.3", "1.9.0"), ("16.14.0", "18.2.0"), ("1.0.0-rc.1", "1.0.0"),
                                                            ("1.0.0", "1.0.0-rc.1"), ("latest", "1.0.0"))],
                         ["same", "ahead", "patch", "minor", "major", "patch", "ahead", None])

    def test_prerelease_parts_compare_numerically(self):
        self.assertEqual([semver.distance(a, b) for a, b in (("1.0.0-rc.9", "1.0.0-rc.10"), ("1.0.0-rc.10", "1.0.0-rc.9"),
                                                            ("1.0.0-1", "1.0.0-alpha"), ("1.0.0-alpha", "1.0.0-alpha.1"))],
                         ["patch", "ahead", "patch", "patch"])


class LockfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_package_lock_v3(self):
        write(self.root, "package-lock.json", json.dumps({"lockfileVersion": 3, "packages": {
            "": {"name": "app"},
            "node_modules/react": {"version": "17.0.2", "dependencies": {"loose-envify": "^1.1.0"}},
            "node_modules/loose-envify": {"version": "1.4.0"},
            "node_modules/@types/react": {"version": "17.0.80"}}}))
        result = lockfile.installed_for(self.root, "")
        self.assertEqual((result["kind"], result["path"]), ("npm", "package-lock.json"))
        self.assertEqual(result["installed"], {"react": "17.0.2", "loose-envify": "1.4.0", "@types/react": "17.0.80"})
        self.assertEqual(result["edges"], [("react", "loose-envify")])

    def test_package_lock_v1_nested(self):
        write(self.root, "package-lock.json", json.dumps({"lockfileVersion": 1, "dependencies": {
            "react": {"version": "16.14.0", "requires": {"prop-types": "^15.6.2"}, "dependencies": {
                "prop-types": {"version": "15.8.1"}}}}}))
        result = lockfile.installed_for(self.root, "")
        self.assertEqual(result["installed"], {"react": "16.14.0", "prop-types": "15.8.1"})
        self.assertIn(("react", "prop-types"), result["edges"])

    def test_yarn_classic(self):
        write(self.root, "yarn.lock", '# yarn lockfile v1\n\nreact@^17.0.2, react@^17.0.0:\n  version "17.0.2"\n'
                                      '  dependencies:\n    loose-envify "^1.1.0"\n\n"@babel/core@^7.0.0":\n  version "7.24.0"\n')
        result = lockfile.installed_for(self.root, "")
        self.assertEqual((result["kind"], result["installed"]), ("yarn", {"react": "17.0.2", "@babel/core": "7.24.0"}))
        self.assertEqual(result["edges"], [("react", "loose-envify")])

    def test_pnpm_importers_and_packages(self):
        write(self.root, "pnpm-lock.yaml", "lockfileVersion: '6.0'\nimporters:\n  .:\n    dependencies:\n      react:\n"
                                           "        specifier: ^18.2.0\n        version: 18.2.0\npackages:\n"
                                           "  /react@18.2.0:\n    dependencies:\n      loose-envify: 1.4.0\n"
                                           "  /loose-envify@1.4.0:\n    resolution: {integrity: x}\n")
        result = lockfile.installed_for(self.root, "")
        self.assertEqual((result["kind"], result["installed"]["react"], result["installed"]["loose-envify"]),
                         ("pnpm", "18.2.0", "1.4.0"))
        self.assertEqual(result["edges"], [("react", "loose-envify")])

    def test_the_nearest_lock_file_above_a_workspace_package_governs_it(self):
        write(self.root, "package-lock.json", json.dumps({"lockfileVersion": 3, "packages": {"node_modules/a": {"version": "1.0.0"}}}))
        write(self.root, "packages/web/package.json", "{}")
        self.assertEqual(lockfile.installed_for(self.root, "packages/web")["path"], "package-lock.json")

    def test_the_copy_nearest_the_project_wins_over_a_nested_one(self):
        write(self.root, "package-lock.json", json.dumps({"lockfileVersion": 3, "packages": {
            "": {"name": "root"},
            "node_modules/a/node_modules/react": {"version": "16.14.0"},
            "node_modules/react": {"version": "17.0.2"},
            "packages/web/node_modules/react": {"version": "18.2.0"},
            "node_modules/web": {"resolved": "packages/web", "link": True}}}))
        self.assertEqual(lockfile.installed_for(self.root, "")["installed"]["react"], "17.0.2")
        self.assertEqual(lockfile.installed_for(self.root, "packages/web")["installed"]["react"], "18.2.0")
        self.assertEqual(lockfile.installed_for(self.root, "packages/api")["installed"]["react"], "17.0.2")

    def test_pnpm_uses_the_project_s_own_importer_and_drops_peer_suffixes(self):
        write(self.root, "pnpm-lock.yaml", "lockfileVersion: 5.4\nimporters:\n  .:\n    dependencies:\n      react: 17.0.2\n"
                                           "  packages/web:\n    dependencies:\n      react: 18.2.0\n"
                                           "      react-dom: 18.2.0_react@18.2.0\n")
        self.assertEqual(lockfile.installed_for(self.root, "")["installed"]["react"], "17.0.2")
        web = lockfile.installed_for(self.root, "packages/web")["installed"]
        self.assertEqual((web["react"], web["react-dom"]), ("18.2.0", "18.2.0"))

    def test_yarn_berry(self):
        write(self.root, "yarn.lock", '__metadata:\n  version: 6\n  cacheKey: 8\n\n"react@npm:^18.2.0":\n  version: 18.2.0\n'
                                      '  dependencies:\n    loose-envify: ^1.1.0\n\n"web@workspace:.":\n  version: 0.0.0-use.local\n')
        result = lockfile.installed_for(self.root, "")
        self.assertEqual((result["kind"], result["installed"]), ("yarn", {"react": "18.2.0"}))
        self.assertEqual(result["edges"], [("react", "loose-envify")])

    def test_no_lock_file_or_an_unreadable_one_is_none_not_an_exception(self):
        self.assertIsNone(lockfile.installed_for(self.root, ""))
        write(self.root, "package-lock.json", "{ not json")
        self.assertIsNone(lockfile.installed_for(self.root, ""))


class Registry(http.server.BaseHTTPRequestHandler):
    seen: list[dict] = []

    def do_GET(self):
        Registry.seen.append({"path": self.path, "accept": self.headers.get("Accept"), "auth": self.headers.get("Authorization")})
        known = {"/react": {"dist-tags": {"latest": "18.2.0"}, "versions": {"16.14.0": {}, "18.2.0": {}}},
                 "/node-sass": {"dist-tags": {"latest": "9.0.0"}, "versions": {"7.0.0": {"deprecated": "no longer supported"}, "9.0.0": {}}},
                 "/@acme%2fui": {"dist-tags": {"latest": "2.0.0"}, "versions": {"2.0.0": {}}}}
        body = known.get(self.path)
        self.send_response(200 if body else 404)
        self.end_headers()
        self.wfile.write(json.dumps(body or {"error": "not found"}).encode("utf-8"))

    def log_message(self, *args):
        pass


class RegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), Registry)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Registry.seen = []
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home, self.root = Path(self.tmp.name) / "home", Path(self.tmp.name) / "repo"
        self.home.mkdir()
        self.root.mkdir()

    def config(self, environ=None):
        return npm_registry.configuration(self.root, "", environ or {}, self.home)

    def test_the_registry_is_found_the_way_npm_finds_it(self):
        self.assertEqual(self.config().default_registry, "https://registry.npmjs.org/")
        write(self.home, ".npmrc", "registry=https://user.example/\n; a comment\n@acme:registry=https://acme.example/npm/\n")
        write(self.root, ".npmrc", "registry=https://project.example/\n")
        config = self.config()
        self.assertEqual(config.registry_for("react"), "https://project.example/")        # the project's wins over the user's
        self.assertEqual(config.registry_for("@acme/ui"), "https://acme.example/npm/")    # a scope has its own
        self.assertEqual(self.config({"NPM_CONFIG_REGISTRY": "https://env.example"}).registry_for("react"),
                         "https://env.example/")                                          # the environment wins over all

    def test_a_token_is_found_for_its_own_registry_only_and_expands_from_the_environment(self):
        write(self.root, ".npmrc", "registry=https://reg.example/npm/\n//reg.example/npm/:_authToken=${MY_TOKEN}\n")
        config = npm_registry.configuration(self.root, "", {"MY_TOKEN": "s3cret"}, self.home)
        self.assertEqual(config.token_for("https://reg.example/npm/"), "s3cret")
        self.assertIsNone(config.token_for("https://other.example/npm/"))

    def test_a_lookup_asks_for_the_abbreviated_document_and_reads_latest_and_deprecations(self):
        config = npm_registry.Config(default_registry=self.url)
        info = npm_registry.lookup(config, "node-sass")
        self.assertEqual((info.latest, info.versions["7.0.0"], info.versions["9.0.0"]), ("9.0.0", "no longer supported", None))
        self.assertEqual(Registry.seen[0]["accept"], npm_registry.ABBREVIATED)

    def test_a_scoped_name_is_asked_with_an_encoded_slash(self):
        info = npm_registry.lookup(npm_registry.Config(default_registry=self.url), "@acme/ui")
        self.assertEqual(info.latest, "2.0.0")
        self.assertEqual(Registry.seen[-1]["path"], "/@acme%2fui")

    def test_a_token_is_sent_only_to_the_registry_it_belongs_to(self):
        host = self.url.split("//", 1)[1]
        with_token = npm_registry.Config(default_registry=self.url, tokens={f"//{host}": "tok"})
        npm_registry.lookup(with_token, "react")
        other = npm_registry.Config(default_registry=self.url, tokens={"//elsewhere.example/": "tok"})
        npm_registry.lookup(other, "react")
        self.assertEqual([r["auth"] for r in Registry.seen], ["Bearer tok", None])

    def test_an_unknown_package_is_none_and_an_unreachable_registry_is_unavailable(self):
        self.assertIsNone(npm_registry.lookup(npm_registry.Config(default_registry=self.url), "nothing-here"))
        with self.assertRaises(npm_registry.Unavailable):
            npm_registry.lookup(npm_registry.Config(default_registry="http://127.0.0.1:1/"), "react", timeout=2)

    def test_a_registry_address_is_stored_without_credentials(self):
        self.assertEqual(npm_registry.normalised("https://user:pw@reg.example:8443/npm/?x=1#f"), "https://reg.example:8443/npm")


class AssessmentTests(unittest.TestCase):
    INFO = {"react": ("18.2.0", {"16.14.0": None, "17.0.2": None, "18.2.0": None}),
            "node-sass": ("9.0.0", {"7.0.0": "no longer supported", "9.0.0": None}),
            "lodash": ("4.17.21", {"4.17.20": None, "4.17.21": None}),
            "enzyme": ("3.11.0", {"3.11.0": None})}

    def setUp(self):
        self.calls = []

    def lookup(self, name):
        self.calls.append(name)
        if name in ("down", "request"):
            return None, "connection refused"
        if name == "private":
            return None, None
        latest, versions = self.INFO[name]
        return npm_registry.PackageInfo(name, latest, versions, "https://registry.example/npm"), None

    def project(self, **packages):
        sections = []
        for name, (version, section) in packages.items():
            sections.append({"package_name": name, "version_raw": version, "declaration_source": section, "is_malformed": False})
        return ("p1", {"relative_path": "web/package.json", "packages": sections})

    def assess_one(self, project, installed=None):
        project_id, parsed = project
        return assess.assess("r1", project_id, parsed, self.lookup, installed, lambda n: "https://registry.example/npm",
                             SHIPPED, semver)

    def run_assess(self, *projects, installed=None):
        installed = installed or {}
        return {r["package_id"]: r for p in projects
                for r in self.assess_one(p, installed.get(p[1]["relative_path"]))}

    def test_outcomes_follow_the_version_distance(self):
        rows = self.run_assess(self.project(**{"react": ("^16.14.0", "dependencies"), "lodash": ("4.17.20", "dependencies")}),
                               self.project(**{"enzyme": ("3.11.0", "devDependencies")}))
        self.assertEqual((rows["react"]["outcome"], rows["react"]["recommended_version"], rows["react"]["classification_method"]),
                         ("upgrade_breaking", "18.2.0", "semver_heuristic"))
        self.assertEqual((rows["lodash"]["outcome"], rows["lodash"]["recommended_version"]), ("upgrade_safe", "4.17.21"))
        self.assertEqual((rows["enzyme"]["outcome"], rows["enzyme"]["recommended_version"]), ("current", None))

    def test_the_installed_version_from_the_lock_file_beats_the_declared_range(self):
        project = self.project(**{"react": ("^16.14.0", "dependencies")})
        rows = self.run_assess(project, installed={"web/package.json": {"installed": {"react": "18.2.0"}}})
        self.assertEqual((rows["react"]["current_version"], rows["react"]["outcome"]), ("18.2.0", "current"))
        self.assertIn("the lock file", rows["react"]["outcome_reason"])

    def test_a_deprecated_installed_version_is_flagged_with_its_scope_and_the_shipped_replacement(self):
        rows = self.run_assess(self.project(**{"node-sass": ("7.0.0", "devDependencies")}))
        row = rows["node-sass"]
        self.assertEqual((row["deprecated"], row["deprecation_scope"], row["deprecation_replacement"], row["package_kind"]),
                         (True, "version", "sass", "build"))

    def test_a_package_on_the_shipped_list_is_deprecated_even_when_the_registry_cannot_be_asked(self):
        row = self.run_assess(self.project(**{"down": ("1.0.0", "dependencies"), "request": ("2.88.2", "dependencies")}))["request"]
        self.assertEqual((row["deprecated"], row["outcome"]), (True, "unknown"))

    def test_an_unreachable_registry_is_unknown_with_the_reason_never_current(self):
        row = self.run_assess(self.project(**{"down": ("1.0.0", "dependencies")}))["down"]
        self.assertEqual(row["outcome"], "unknown")
        self.assertIn("connection refused", row["outcome_reason"])

    def test_a_package_the_registry_does_not_know_and_a_workspace_link_are_unknown(self):
        rows = self.run_assess(self.project(**{"private": ("1.0.0", "dependencies"), "local": ("workspace:*", "dependencies")}))
        self.assertIn("does not know", rows["private"]["outcome_reason"])
        self.assertIn("not a registry version", rows["local"]["outcome_reason"])
        self.assertNotIn("local", self.calls)  # a workspace link is never asked of the registry

    def test_rows_carry_ids_and_the_registry(self):
        every = self.assess_one(self.project(react=("17.0.2", "dependencies")))
        self.assertEqual((every[0]["tech_stack_id"], every[0]["feed_source"], every[0]["feed_name"], every[0]["repository_id"]),
                         ("npm", "npm_registry", "registry.example", "r1"))
        self.assertEqual(len(every[0]["id"]), 64)

    def test_a_package_in_two_sections_gets_one_row_from_the_runtime_one_and_is_asked_once(self):
        project = ("p1", {"relative_path": "web/package.json", "packages": [
            {"package_name": "react", "version_raw": "17.0.2", "declaration_source": "devDependencies", "is_malformed": False},
            {"package_name": "react", "version_raw": "17.0.2", "declaration_source": "dependencies", "is_malformed": False}]})
        rows = self.assess_one(project)
        self.assertEqual([(r["package_id"], r["package_kind"]) for r in rows], [("react", "runtime")])
        self.assertEqual(self.calls, ["react"])

    def test_a_registry_tag_is_assessed_from_the_lock_file_and_otherwise_says_why_not(self):
        project = self.project(**{"react": ("latest", "dependencies"), "lodash": ("*", "dependencies")})
        rows = self.run_assess(project, installed={"web/package.json": {"installed": {"react": "17.0.2"}}})
        self.assertEqual((rows["react"]["current_version"], rows["react"]["outcome"]), ("17.0.2", "upgrade_breaking"))
        self.assertEqual(rows["lodash"]["outcome"], "unknown")
        self.assertIn("registry tag '*'", rows["lodash"]["outcome_reason"])
        self.assertNotIn("lodash", self.calls)

    def test_an_alias_is_assessed_as_the_package_it_names(self):
        rows = self.run_assess(self.project(**{"my-react": ("npm:react@^16.14.0", "dependencies")}))
        self.assertEqual((rows["my-react"]["current_version"], rows["my-react"]["outcome"]), ("16.14.0", "upgrade_breaking"))
        self.assertEqual(self.calls, ["react"])

    def test_registry_names_are_what_the_assessment_may_ask(self):
        _pid, parsed = self.project(**{"a": ("npm:react@1.0.0", "dependencies"), "b": ("file:../b", "dependencies"),
                                       "c": ("next", "dependencies"), "lodash": ("^4.0.0", "dependencies")})
        self.assertEqual(assess.registry_names(parsed, semver), {"react", "c", "lodash"})

    def test_it_works_on_what_the_discovery_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "package.json", json.dumps({"dependencies": {"react": "16.14.0"}, "devDependencies": {"lodash": "4.17.20"}}))
            parsed = discovery.DISCOVERY.parse(root / "package.json", root)
        rows = self.run_assess(("p1", parsed))
        self.assertEqual({k: v["outcome"] for k, v in rows.items()}, {"react": "upgrade_breaking", "lodash": "upgrade_safe"})


if __name__ == "__main__":
    unittest.main()
