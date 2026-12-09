"""The npm pack's React code analyzer: real TypeScript compiler API on small fixture files.

Needs Node and the `typescript` package. The analyzer folder's own node_modules is used when it has been installed
(`npm ci` in techstacks/npm/analyzer); otherwise the frontend's installed copy stands in, so a development checkout
tests without downloading anything. With neither, the tests are skipped and say why.
"""
import importlib.util
import re
import shutil
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("npm_pack_analyzer", PACK / "analyzer.py")
analyzer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analyzer)

OWN = PACK / "analyzer" / "node_modules"
FRONTEND = PACK.parents[1] / "frontend" / "node_modules"
EXTRA_ENV = {} if (OWN / "typescript").is_dir() else {"NODE_PATH": str(FRONTEND)}
AVAILABLE = shutil.which("node") is not None and ((OWN / "typescript").is_dir() or (FRONTEND / "typescript").is_dir())


def write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


CLASS_COMPONENT = """import React from 'react'
export class Counter extends React.Component {
  componentWillMount() { this.setState({ n: 0 }) }
  componentWillReceiveProps(next) {}
  componentDidMount() {}
  render() { return <div>{this.state.n}</div> }
}
"""
PURE_NAMED = """import { PureComponent } from 'react'
export default class extends PureComponent {
  UNSAFE_componentWillUpdate() {}
  render() { return null }
}
"""
FUNCTION_COMPONENT = """import React, { useState } from 'react'
export function Counter() { const [n] = useState(0); return <div>{n}</div> }
"""
NOT_REACT = """import { Component } from './my-own-components'
export class Widget extends Component { componentWillMount() {} }
class Plain { componentWillMount() {} }
"""
ENZYME_TEST = """import { shallow, mount } from 'enzyme'
import Counter from './Counter'
it('renders', () => { shallow(<Counter />) })
"""
ENZYME_REQUIRE = "const enzyme = require('enzyme')\n"
REDUX = """import { createStore, combineReducers } from 'redux'
export const store = createStore(combineReducers({}))
"""
REDUX_TOOLKIT = """import { configureStore } from '@reduxjs/toolkit'
export const store = configureStore({ reducer: {} })
"""


class SharedListsTests(unittest.TestCase):
    def test_the_folders_skipped_and_the_extensions_read_are_the_same_in_python_and_in_the_analyzer(self):
        script = (PACK / "analyzer" / "analyze.mjs").read_text(encoding="utf-8")

        def js_set(name):
            body = re.search(rf"const {name} = new Set\(\[(.*?)\]\)", script, re.S).group(1)
            return set(re.findall(r"'([^']+)'", body))
        pack = importlib.util.module_from_spec(importlib.util.spec_from_file_location("npm_pack__pack_lists", PACK / "_pack.py"))
        pack.__spec__.loader.exec_module(pack)
        self.assertEqual(js_set("SKIP_DIRS"), set(pack.SKIP_DIRS))
        self.assertEqual(js_set("SKIP_DIRS"), set(analyzer.SKIP_DIRS))
        self.assertEqual(js_set("EXTENSIONS"), set(pack.SOURCE_EXTENSIONS))
        self.assertEqual(js_set("EXTENSIONS"), set(analyzer.SOURCE_EXTENSIONS))


class CacheTests(unittest.TestCase):
    """One scan's steps share the analyzer's document; a changed source file makes it run again. No Node needed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root, self.job = Path(self.tmp.name) / "repo", Path(self.tmp.name) / "job"
        self.root.mkdir()
        self.runs = []
        original = analyzer._run
        self.addCleanup(setattr, analyzer, "_run", original)
        analyzer._run = lambda root, timeout, env: self.runs.append(root) or {"analyzer_version": "x", "modules": []}

    def test_the_document_is_made_once_per_scan_and_again_when_a_source_file_changes(self):
        write(self.root, "src/a.js", "export const a = 1\n")
        write(self.root, "node_modules/x/index.js", "1\n")
        first = analyzer.analyze(self.root, cache_dir=self.job)
        self.assertEqual(analyzer.analyze(self.root, cache_dir=self.job), first)
        self.assertEqual(len(self.runs), 1)
        write(self.root, "node_modules/x/index.js", "2; // not read by the analyzer, so not a change\n")
        analyzer.analyze(self.root, cache_dir=self.job)
        self.assertEqual(len(self.runs), 1)
        write(self.root, "src/a.js", "export const a = 22\n")
        analyzer.analyze(self.root, cache_dir=self.job)
        self.assertEqual(len(self.runs), 2)

    def test_without_a_run_folder_or_with_a_test_environment_nothing_is_kept(self):
        analyzer.analyze(self.root)
        analyzer.analyze(self.root, cache_dir=self.job, extra_env={"NODE_PATH": "x"})
        self.assertEqual(len(self.runs), 2)
        self.assertFalse((self.job / analyzer.CACHE_FOLDER).exists())


@unittest.skipUnless(AVAILABLE, "Node.js and the typescript package are needed (npm ci in techstacks/npm/analyzer)")
class AnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()

    def run_analyzer(self) -> dict:
        return analyzer.analyze(self.root, extra_env=EXTRA_ENV)

    def found(self, document: dict):
        return [(s["source_path"], s["signal_name"], s["value"], s["line_start"]) for s in document["signals"]]

    def test_a_class_component_and_its_legacy_lifecycle_methods(self):
        write(self.root, "src/Counter.jsx", CLASS_COMPONENT)
        document = self.run_analyzer()
        self.assertEqual(self.found(document), [
            ("src/Counter.jsx", "REACT_CLASS_COMPONENT", "Counter", 2),
            ("src/Counter.jsx", "REACT_LEGACY_LIFECYCLE", "componentWillMount", 3),
            ("src/Counter.jsx", "REACT_LEGACY_LIFECYCLE", "componentWillReceiveProps", 4),
        ])
        self.assertEqual(([m["source_path"] for m in document["modules"]], document["failures"]), (["src/Counter.jsx"], []))

    def test_an_anonymous_class_extending_a_named_import_and_an_unsafe_method(self):
        write(self.root, "src/Pure.js", PURE_NAMED)
        self.assertEqual(self.found(self.run_analyzer()), [
            ("src/Pure.js", "REACT_CLASS_COMPONENT", "(anonymous)", 2),
            ("src/Pure.js", "REACT_LEGACY_LIFECYCLE", "UNSAFE_componentWillUpdate", 3),
        ])

    def test_function_components_and_non_react_classes_are_not_reported(self):
        write(self.root, "src/Fn.jsx", FUNCTION_COMPONENT)
        write(self.root, "src/Other.js", NOT_REACT)  # a Component that does not come from 'react'
        self.assertEqual(self.found(self.run_analyzer()), [])

    def test_enzyme_by_import_and_by_require(self):
        write(self.root, "src/Counter.test.js", ENZYME_TEST)
        write(self.root, "src/setup.js", ENZYME_REQUIRE)
        self.assertEqual(self.found(self.run_analyzer()), [
            ("src/Counter.test.js", "REACT_ENZYME_IMPORT", "enzyme", 1),
            ("src/setup.js", "REACT_ENZYME_IMPORT", "enzyme", 1),
        ])

    def test_redux_create_store_but_not_redux_toolkit(self):
        write(self.root, "src/store.ts", REDUX)
        write(self.root, "src/toolkit.ts", REDUX_TOOLKIT)
        self.assertEqual(self.found(self.run_analyzer()), [("src/store.ts", "REACT_REDUX_CREATE_STORE", "createStore", 2)])

    def test_installed_and_built_output_is_not_read(self):
        write(self.root, "node_modules/lib/index.js", CLASS_COMPONENT)
        write(self.root, "dist/bundle.js", CLASS_COMPONENT)
        document = self.run_analyzer()
        self.assertEqual((document["modules"], document["signals"]), ([], []))

    def test_the_output_is_the_same_every_time_and_wherever_the_repository_is(self):
        write(self.root, "src/Counter.jsx", CLASS_COMPONENT)
        write(self.root, "src/store.ts", REDUX)
        first = self.run_analyzer()
        other = Path(self.tmp.name) / "a-different-folder-name"
        shutil.copytree(self.root, other)
        self.root = other
        self.assertEqual(first, self.run_analyzer())

    def test_a_file_that_does_not_parse_cleanly_still_gives_a_result(self):
        write(self.root, "src/Broken.jsx", "import React from 'react'\nclass A extends React.Component { render( {")
        document = self.run_analyzer()  # the compiler recovers: no crash, and the class is still seen
        self.assertEqual(document["failures"], [])
        self.assertIn("REACT_CLASS_COMPONENT", [s["signal_name"] for s in document["signals"]])

    def test_fetch_and_axios_calls_with_their_verbs_urls_and_how_much_of_the_url_is_known(self):
        write(self.root, "src/api.ts", """import axios from 'axios'
const BASE = 'https://api.client-a.example'
const http = axios.create({ baseURL: '/api/v1' })
export const a = () => fetch('/api/orders')
export const b = () => fetch(`${BASE}/orders`, { method: 'POST' })
export const c = (id: string) => fetch(`/api/orders/${id}`)
export const d = (u: string) => fetch(u)
export const e = () => axios.get('/api/customers')
export const f = () => axios({ url: '/api/ping', method: 'put' })
export const g = () => http.delete('/items/1')
export const h = () => window.fetch('/api/w')
export const i = () => other.get('/not-axios')
""")
        calls = {c["line_start"]: c for c in self.run_analyzer()["calls"]}
        by = lambda n: (calls[n]["library"], calls[n]["verb"], calls[n]["url"], calls[n]["resolution"])
        self.assertEqual(by(4), ("fetch", "GET", "/api/orders", "resolved"))
        self.assertEqual(by(5), ("fetch", "POST", "https://api.client-a.example/orders", "resolved"))
        self.assertEqual(by(6), ("fetch", "GET", "/api/orders/{id}", "partial"))
        self.assertEqual((calls[7]["resolution"], calls[7]["placeholder"]), ("unresolved", "u"))
        self.assertEqual(by(8), ("axios", "GET", "/api/customers", "resolved"))
        self.assertEqual(by(9), ("axios", "PUT", "/api/ping", "resolved"))
        self.assertEqual(by(10), ("axios", "DELETE", "/api/v1/items/1", "resolved"))
        self.assertEqual(by(11), ("fetch", "GET", "/api/w", "resolved"))
        self.assertNotIn(12, calls)

    def test_superagent_calls_also_through_the_superagent_promise_wrapper(self):
        write(self.root, "src/agent.js", """import superagentPromise from 'superagent-promise'
import _superagent from 'superagent'
const superagent = superagentPromise(_superagent, global.Promise)
const API_ROOT = 'https://api.client-a.example/api'
const requests = {
  del: url => superagent.del(`${API_ROOT}${url}`).then(r => r.body),
  get: url => superagent.get(`${API_ROOT}${url}`).then(r => r.body),
  put: (url, body) => superagent.put(`${API_ROOT}${url}`, body),
  post: (url, body) => superagent.post(`${API_ROOT}${url}`, body),
}
export const plain = () => _superagent.get('/plain')
export const old = () => _superagent('PATCH', '/old')
export const other = () => notSuperagent.get('/not')
""")
        calls = {c["line_start"]: c for c in self.run_analyzer()["calls"]}
        by = lambda n: (calls[n]["library"], calls[n]["verb"], calls[n]["url"], calls[n]["resolution"])
        self.assertEqual(by(6), ("superagent", "DELETE", "https://api.client-a.example/api{url}", "partial"))
        self.assertEqual(by(7), ("superagent", "GET", "https://api.client-a.example/api{url}", "partial"))
        self.assertEqual(by(8)[:2], ("superagent", "PUT"))
        self.assertEqual(by(9)[:2], ("superagent", "POST"))
        self.assertEqual(by(11), ("superagent", "GET", "/plain", "resolved"))
        self.assertEqual(by(12), ("superagent", "PATCH", "/old", "resolved"))
        self.assertNotIn(13, calls)

    def test_a_wrapper_of_the_files_own_gives_each_call_its_real_path(self):
        write(self.root, "src/agent.js", """import superagent from 'superagent'
const ROOT = 'https://api.client-a.example/api'
const requests = {
  get: url => superagent.get(`${ROOT}${url}`),
  post: (url, body) => superagent.post(`${ROOT}${url}`, body),
}
const current = () => requests.get('/user')
const login = (u) => requests.post('/users/login', u)
const one = slug => requests.get(`/articles/${slug}`)
""")
        calls = {c["line_start"]: c for c in self.run_analyzer()["calls"]}
        self.assertEqual((calls[7]["verb"], calls[7]["resolution"]), ("GET", "resolved"))
        self.assertEqual((calls[8]["verb"], calls[8]["resolution"]), ("POST", "resolved"))
        self.assertEqual(calls[9]["resolution"], "partial")
        self.assertEqual(sorted(c["url"] for c in calls.values()), [
            "https://api.client-a.example/api/articles/{slug}", "https://api.client-a.example/api/user",
            "https://api.client-a.example/api/users/login"])
        self.assertNotIn(4, calls)  # the wrapper's own generic calls are gone
        self.assertNotIn(5, calls)

    def test_other_http_clients_are_read_by_their_import_and_a_method_name_alone_is_not_a_call(self):
        write(self.root, "src/clients.js", """import got from 'got'
import ky from 'ky'
import nodeFetch from 'node-fetch'
import $ from 'jquery'
import request from 'request'
const axios = require('axios')
const api = got.extend({ prefixUrl: 'https://api.client-a.example' })
export const a = () => got.get('/a')
export const b = () => api.post('v1/b')
export const c = () => got('/c', { method: 'PUT' })
export const d = () => ky.delete('/d')
export const e = () => nodeFetch('/e', { method: 'POST' })
export const f = () => $.ajax({ url: '/f', type: 'PATCH' })
export const g = () => $.getJSON('/g')
export const h = () => request.get('/h')
export const i = () => axios.get('/i')
const xhr = new XMLHttpRequest()
xhr.open('GET', '/j')
const cache = new Map()
cache.get('key')
store.get('/not-a-call')
other.post('/nor-this')
""")
        calls = {c["line_start"]: c for c in self.run_analyzer()["calls"]}
        by = lambda n: (calls[n]["library"], calls[n]["verb"], calls[n]["url"])
        self.assertEqual(by(8), ("got", "GET", "/a"))
        self.assertEqual(by(9), ("got", "POST", "https://api.client-a.example/v1/b"))
        self.assertEqual(by(10), ("got", "PUT", "/c"))
        self.assertEqual(by(11), ("ky", "DELETE", "/d"))
        self.assertEqual(by(12), ("node-fetch", "POST", "/e"))
        self.assertEqual(by(13), ("jquery", "PATCH", "/f"))
        self.assertEqual(by(14), ("jquery", "GET", "/g"))
        self.assertEqual(by(15), ("request", "GET", "/h"))
        self.assertEqual(by(16), ("axios", "GET", "/i"))
        self.assertEqual(by(18), ("XMLHttpRequest", "GET", "/j"))
        self.assertEqual(sorted(calls), [8, 9, 10, 11, 12, 13, 14, 15, 16, 18])  # Map.get, store.get and other.post are not calls

    def test_a_load_by_a_computed_path_is_recorded_and_a_literal_one_is_not(self):
        write(self.root, "src/routes.js", """const page = (name) => import(`./pages/${name}`)
const legacy = (name) => require(name)
const fixed = () => import('./pages/Home')
const plain = require('./plain')
""")
        modules = {m["source_path"]: m for m in self.run_analyzer()["modules"]}
        loads = modules["src/routes.js"]["computed_loads"]
        self.assertEqual([(l["kind"], l["line_start"]) for l in loads], [("dynamic", 1), ("require", 2)])
        self.assertEqual([i["specifier"] for i in modules["src/routes.js"]["imports"]], ["./pages/Home", "./plain"])

    def test_modules_give_imports_mocks_suites_tests_and_members_with_logic(self):
        write(self.root, "src/Orders.test.tsx", """import { render } from '@testing-library/react'
import Orders from './Orders'
const api = require('../api/client')
jest.mock('./useOrders')
// it('commented out', () => {})
describe('Orders', () => {
  beforeEach(() => {})
  it('lists orders', () => {})
  test.each([[1], [2]])('counts %i', (n) => {})
  describe('when empty', () => { it.skip('says so', () => {}) })
})
test.describe('playwright suite', () => { test('opens', async () => {}) })
fetch('https://api.client-a.example/x')
""")
        write(self.root, "src/Orders.tsx", """export const LIMIT = 10
export function Orders() { return <ul /> }
export const Row = ({ o }: any) => <li>{o}</li>
function noop() {}
class Store { constructor() { this.a = 1 } get size() { return 0 } handle = () => { this.a += 1 } }
export default connect(map)(function Wrapped() { return null })
export { helper } from './helper'
""")
        write(self.root, "src/constants.js", "export const A = 1\nexport default { b: 2 }\nmodule.exports = { c: 3 }\n")
        modules = {m["source_path"]: m for m in self.run_analyzer()["modules"]}

        spec = modules["src/Orders.test.tsx"]
        self.assertEqual([(i["specifier"], i["kind"]) for i in spec["imports"]],
                         [("@testing-library/react", "import"), ("./Orders", "import"), ("../api/client", "require")])
        self.assertEqual([m["specifier"] for m in spec["mocks"]], ["./useOrders"])
        self.assertEqual([(s["name"], s["depth"]) for s in spec["suites"]],
                         [("Orders", 0), ("when empty", 1), ("playwright suite", 0)])
        self.assertEqual([t["name"] for t in spec["tests"]], ["lists orders", "counts %i", "says so", "opens"])
        self.assertEqual(spec["urls"], ["https://api.client-a.example/x"])

        # Orders, Row, Store's constructor, getter and arrow property, and the wrapped function; not noop, not LIMIT.
        self.assertEqual(modules["src/Orders.tsx"]["logic_members"], 6)
        self.assertEqual([(i["specifier"], i["kind"]) for i in modules["src/Orders.tsx"]["imports"]], [("./helper", "export")])
        self.assertEqual(modules["src/constants.js"]["logic_members"], 0)


class UnavailableTests(unittest.TestCase):
    def test_a_missing_typescript_package_is_reported_with_the_fix(self):
        if shutil.which("node") is None:
            self.skipTest("Node.js is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            # Isolated node: nothing on NODE_PATH, and the analyzer folder has no node_modules when not installed.
            if (OWN / "typescript").is_dir():
                self.skipTest("typescript is installed for the analyzer, so it cannot be missing here")
            with self.assertRaises(analyzer.AnalyzerUnavailable) as raised:
                analyzer.analyze(Path(tmp), extra_env={"NODE_PATH": ""})
        self.assertIn("npm ci", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
