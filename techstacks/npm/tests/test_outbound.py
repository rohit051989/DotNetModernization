"""The npm pack's outbound step (outbound.py): URL normalisation and the grouping of calls into rows. Pure, no database."""
import importlib.util
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("npm_pack_outbound", PACK / "outbound.py")
outbound = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outbound)

PROJECTS = [("p-root", "package.json"), ("p-web", "apps/web/package.json")]


def call(path, line, url, verb="GET", library="fetch", resolution="resolved", placeholder=None):
    return {"library": library, "verb": verb, "url": url, "resolution": resolution, "placeholder": placeholder,
            "source_path": path, "line_start": line, "line_end": line}


class NormaliseTests(unittest.TestCase):
    def test_an_absolute_url_is_split_and_loses_userinfo_query_and_fragment(self):
        e = outbound.normalise("HTTPS://user:pw@Api.Client-A.example:8443/orders?token=1#x", "resolved", None)
        self.assertEqual((e["scheme"], e["host"], e["port"], e["path"]), ("https", "api.client-a.example", 8443, "/orders"))

    def test_a_relative_url_is_a_path_with_no_host(self):
        e = outbound.normalise("/api/orders?x=1", "resolved", None)
        self.assertEqual((e["scheme"], e["host"], e["path"]), (None, None, "/api/orders"))

    def test_a_partial_url_keeps_its_unknown_part_and_its_resolution(self):
        e = outbound.normalise("/api/orders/{id}", "partial", "id")
        self.assertEqual((e["path"], e["resolution"], e["placeholder"]), ("/api/orders/{id}", "partial", "id"))

    def test_an_unknown_url_has_no_parts(self):
        e = outbound.normalise(None, "unresolved", "u")
        self.assertEqual((e["path"], e["resolution"], e["placeholder"]), (None, "unresolved", "u"))

    def test_a_host_that_is_a_placeholder_is_not_split(self):
        e = outbound.normalise("https://{host}/orders", "partial", "host")
        self.assertEqual((e["host"], e["path"]), (None, "https://{host}/orders"))


class BuildTests(unittest.TestCase):
    def test_a_call_belongs_to_the_deepest_project_that_holds_its_file(self):
        self.assertEqual(outbound.project_of("apps/web/src/a.ts", PROJECTS), "p-web")
        self.assertEqual(outbound.project_of("src/a.ts", PROJECTS), "p-root")
        self.assertIsNone(outbound.project_of("src/a.ts", [("p-web", "apps/web/package.json")]))

    def test_calls_to_one_endpoint_are_one_row_with_each_verb_and_call_site(self):
        built = outbound.build("r", PROJECTS, [
            call("apps/web/a.ts", 3, "/api/orders", "GET"), call("apps/web/b.ts", 9, "/api/orders", "POST", "axios"),
            call("apps/web/b.ts", 12, "/api/customers")])
        self.assertEqual(len(built["rows"]), 2)
        orders = next(r for r in built["rows"] if r["endpoint"]["path"] == "/api/orders")
        self.assertEqual((orders["verbs"], orders["libraries"], len(orders["call_sites"])), (["GET", "POST"], ["axios", "fetch"], 2))
        self.assertEqual(built["summary"], {"invocationCount": 2, "unusedCount": 0, "countByMechanism": {"http_client": 2},
                                           "countByVerdict": {"compatible": 2}})

    def test_every_project_is_summarised_and_a_call_outside_all_of_them_is_counted_not_stored(self):
        built = outbound.build("r", [("p-web", "apps/web/package.json")], [call("apps/web/a.ts", 1, "/x"), call("tools/b.ts", 1, "/y")])
        self.assertEqual(built["unplaced"], 1)
        self.assertEqual([(p["projectPath"], p["status"]) for p in built["project_summaries"]], [("apps/web/package.json", "SCANNED")])

    def test_the_same_calls_give_the_same_rows_and_ids(self):
        calls = [call("package.json".replace("package.json", "a.ts"), 1, "/a"), call("b.ts", 2, "https://h.example/b")]
        self.assertEqual(outbound.build("r", PROJECTS, calls), outbound.build("r", PROJECTS, list(reversed(calls))))


if __name__ == "__main__":
    unittest.main()
