"""Several owners per repository (app.repositories.owners; docs/VDI-SETUP.md, "Owners of a repository").

A two-project repository is registered by Ann on her machine; an admin adds Bob, who works from his own clone on his own
machine, and later Dan, on a third machine. Machines are simulated (tests.test_scope_change.on); every job is the real
one, run before the call returns, with two conversion modes configured (tests.conversion_mode_harness). In order:

1. a second owner with no clone recorded on his machine is stopped, saying how to record it; with one, his rescan runs
   the full discovery on his clone and prepares his own next number; Ann's conversion is untouched and not superseded;
   each conversion records its owner, machine and checkout, and the Conversion tab groups them, the reader's first,
   another machine's read-only;
2. each owner has their own scope: Bob's scope change prepares his next number with the short job, superseding only
   his own; Ann's scope change is refused while the latest discovery came from Bob's clone, with the offer to rescan;
   after her rescan it prepares her next number, superseding only hers;
3. numbers stay unique when two owners prepare at once;
4. a removed owner is refused a rescan, a scope change and a new conversion, but still verifies and checks the stages
   of his own conversion, from his machine; another's he may not touch;
5. a new owner with no clone recorded is stopped with the message; with one, his rescan runs the full discovery and
   prepares the next number in the mode he chose, superseding nothing of anyone else's;
6. deleting is refused while the repository has any owner; removing the last leaves it ownerless and read-only, and
   only then can an admin delete it.

Uses stdlib unittest. About ten minutes: five discovery runs and one verification.
"""
import threading
import unittest
import uuid
from pathlib import Path

from app import models
from app.auth import service
from app.engine import convert, modes, numbers
from tests.conversion_mode_harness import LIB, STAND_IN, ModeRepositories, configured, stand_in_extension
from tests.test_scope_change import DISCOVERY, PASSWORD, git
from tests.tiers import slow

ENGAGEMENT = "t-engagement-repository-owners"
RESCOPE = "conversion-rescope"
AI = modes.AI


@slow
class SeveralOwners(ModeRepositories, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context = [stand_in_extension(), configured(f"{AI},{STAND_IN}")]
        for c in cls.context:
            c.__enter__()
        cls.start(ENGAGEMENT)
        tag = uuid.uuid4().hex[:6]
        cls.bob = (rf"CORP\bob{tag}", f"HOST-B2-{tag}", f"bob-{tag}")
        cls.dan = (rf"CORP\dan{tag}", f"HOST-C-{tag}", f"dan-{tag}")
        for (account, host, login), name in ((cls.bob, "Bob"), (cls.dan, "Dan")):
            cls.users.append(service.create_user(cls.db, login=login, name=name, windows_account=account, role="developer",
                                                 host_names=[host], password=PASSWORD, must_change_password=False).id)
        cls.db.commit()
        cls.bob_id, cls.dan_id = cls.users[-2], cls.users[-1]
        cls.ann_root = cls.make_repository("Owned")
        cls.repo = cls.register(cls.ann_root, AI)
        cls.bob_root = Path(cls.tmp.name).resolve() / "BobsClone"
        git(cls.ann_root.parent, "clone", "-q", str(cls.ann_root), str(cls.bob_root))
        cls.dan_root = Path(cls.tmp.name).resolve() / "DansClone"
        git(cls.ann_root.parent, "clone", "-q", str(cls.ann_root), str(cls.dan_root))
        cls.change_owners("POST", cls.bob_id)

    @classmethod
    def tearDownClass(cls):
        cls.stop()
        for c in reversed(cls.context):
            c.__exit__(None, None, None)

    # ---------- helpers

    @classmethod
    def change_owners(cls, method: str, user_id, expect: int = 200):
        cls.db.expire_all()
        version = cls.db.get(models.Repository, cls.repo.id).owners_version
        url = f"/api/repositories/{cls.repo.id}/owners" + (f"/{user_id}" if method == "DELETE" else "")
        answer = cls.request(cls.admin, method, url, {"user_id": str(user_id)} if method == "POST" else None, version)
        assert answer.status == expect, answer.body
        return answer

    def record_clone(self, user_id, host: str, path: Path) -> None:
        self.db.add(models.RepositoryClone(repository_id=self.repo.id, user_id=user_id, hostname=host, local_path=str(path)))
        self.db.commit()

    def mine(self, owner_id) -> list[dict]:
        return [r for r in convert.records(ENGAGEMENT, self.repo.slug) if (r.get("owner") or {}).get("userId") == str(owner_id)]

    def tab(self, who) -> dict:
        answer = self.request(who, "GET", f"/api/repositories/{self.repo.id}/conversions")
        self.assertEqual(answer.status, 200, answer.body)
        return answer.json()

    def scope(self, who) -> dict:
        return self.request(who, "GET", f"/api/repositories/{self.repo.id}/scope").json()

    def ann_id(self):
        return self.users[0]

    # ---------- the scenario

    def test_1_a_second_owner_rescans_from_his_own_clone_and_gets_his_own_conversion(self):
        stopped = self.rescan(self.repo, AI, who=self.bob)
        self.assertEqual((stopped.status, stopped.code), (409, "CLONE_PATH"), stopped.body)
        self.assertIn(f"no clone of {self.repo.name} recorded on {self.bob[1]}", stopped.message)

        ann_one = self.mine(self.ann_id())[-1]
        kept = self.fingerprint(self.repo, ann_one)
        self.record_clone(self.bob_id, self.bob[1], self.bob_root)
        discoveries = len(self.executions(self.repo))
        self.launched(self.rescan(self.repo, AI, who=self.bob))
        self.assertEqual(len(self.executions(self.repo)), discoveries + 1)            # the full discovery, on his clone
        bobs = self.mine(self.bob_id)
        self.assertEqual(len(bobs), 1)
        two = bobs[0]
        self.assertGreater(two["number"], ann_one["number"])
        self.assertEqual((two["owner"]["name"], two["machine"], two["checkout"]), ("Bob", self.bob[1], str(self.bob_root)))
        self.assertTrue(Path(two["worktree"]).exists())
        self.assertIn(f"refs/heads/{two['branch']}", git(self.bob_root, "show-ref"))            # a branch of his clone
        self.assertIsNone(convert.record(ENGAGEMENT, self.repo.slug, ann_one["number"]).get("supersededBy"))
        self.assertEqual(self.fingerprint(self.repo, ann_one), kept)                          # Ann's: exactly as it was
        self.db.expire_all()
        fresh = self.db.get(models.Repository, self.repo.id)
        self.assertEqual((fresh.local_path, fresh.registered_host), (str(self.bob_root), self.bob[1]))
        self.assertEqual(numbers.row(self.db, self.repo.id, two["number"]).hostname, self.bob[1])

        # Ann's tab: her conversion first and hers to act on; Bob's from his machine, read-only.
        with_ann = self.tab(self.ann)
        self.assertEqual(with_ann["acting_owner"], str(self.ann_id()))
        self.assertTrue(with_ann["has_conversion_here"])
        entries = {e["number"]: e for e in with_ann["conversions"]}
        self.assertIsNone(entries[ann_one["number"]]["held_on"])
        self.assertEqual(entries[two["number"]]["held_on"], f"on Bob's machine ({self.bob[1]})")
        self.assertEqual(entries[two["number"]]["owner_name"], "Bob")

    def test_2_each_owner_has_their_own_scope_and_supersedes_only_their_own(self):
        bob_latest = self.mine(self.bob_id)[-1]
        ann_latest = self.mine(self.ann_id())[-1]
        ann_kept = self.fingerprint(self.repo, ann_latest)
        self.assertEqual(self.scope(self.bob)["owner"]["name"], "Bob")
        discoveries, rescopes = len(self.executions(self.repo)), len(self.executions(self.repo, RESCOPE))
        self.launched(self.change_scope_as(self.bob, [LIB], 0), "prepare_job_execution_id")
        self.assertEqual((len(self.executions(self.repo)), len(self.executions(self.repo, RESCOPE))),
                         (discoveries, rescopes + 1))                                    # the short job, no discovery
        bob_new = self.mine(self.bob_id)[-1]
        self.assertEqual(bob_new["scope"]["excluded"], [LIB])
        self.assertEqual(convert.record(ENGAGEMENT, self.repo.slug, bob_latest["number"])["supersededBy"]["number"],
                         bob_new["number"])
        self.assertIsNone(convert.record(ENGAGEMENT, self.repo.slug, ann_latest["number"]).get("supersededBy"))
        self.assertEqual(self.fingerprint(self.repo, ann_latest), ann_kept)
        self.assertEqual([p["path"] for p in self.scope(self.bob)["projects"] if p["excluded"]], [LIB])
        self.assertEqual([p["path"] for p in self.scope(self.ann)["projects"] if p["excluded"]], [])   # hers: every project

        refused = self.change_scope_as(self.ann, [LIB], 0)                   # the latest discovery was Bob's clone
        self.assertEqual((refused.status, refused.code), (409, "RESCAN_FIRST"), refused.body)
        self.assertIn("the latest discovery scanned another clone", refused.message)
        self.assertIn("Rescan the repository", refused.message)
        self.launched(self.rescan(self.repo, AI, who=self.ann))
        self.assertEqual(self.mine(self.ann_id())[-1]["number"], ann_latest["number"])   # her unrun one, refreshed in place
        self.launched(self.change_scope_as(self.ann, [LIB], 0), "prepare_job_execution_id")
        ann_new = self.mine(self.ann_id())[-1]
        self.assertGreater(ann_new["number"], bob_new["number"])
        self.assertEqual(convert.record(ENGAGEMENT, self.repo.slug, ann_latest["number"])["supersededBy"]["number"],
                         ann_new["number"])
        self.assertIsNone(convert.record(ENGAGEMENT, self.repo.slug, bob_new["number"]).get("supersededBy"))

    def change_scope_as(self, who, excluded, version):
        return self.request(who, "PUT", f"/api/repositories/{self.repo.id}/scope",
                            {"excluded": excluded, "reason": "a scope change", "mode": AI}, version)

    def test_3_numbers_stay_unique_when_two_owners_prepare_at_once(self):
        got: list[int] = []
        lock = threading.Lock()
        start = threading.Barrier(2)

        def prepare(owner, host):
            start.wait()
            for _ in range(10):
                n = numbers.allocate(self.db, self.repo.id, owner, host)
                with lock:
                    got.append(n)

        threads = [threading.Thread(target=prepare, args=(self.ann_id(), self.ann[1])),
                   threading.Thread(target=prepare, args=(self.bob_id, self.bob[1]))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(got), 20)
        self.assertEqual(len(set(got)), 20)                                  # never the same number twice
        self.assertEqual(sorted(got), list(range(min(got), min(got) + 20)))
        for n in got:
            numbers.release(self.db, self.repo.id, n)

    def test_4_a_removed_owner_keeps_his_conversions_but_starts_nothing(self):
        bobs = self.mine(self.bob_id)[-1]
        self.run_conversion(bobs)
        self.change_owners("DELETE", self.bob_id)
        url = f"/api/repositories/{self.repo.id}"
        for method, path, body in (("POST", "/rescan", {"mode": AI}), ("POST", "/conversions", {"mode": AI}),
                                   ("PUT", "/scope", {"excluded": [], "mode": AI})):
            refused = self.request(self.bob, method, url + path, body, 1 if method == "PUT" else None)
            self.assertEqual((refused.status, refused.code), (403, "NOT_ALLOWED"), (path, refused.body))
        checked = self.request(self.bob, "POST", f"{url}/conversions/{bobs['number']}/stages/check")
        self.assertEqual(checked.status, 200, checked.body)                  # his own conversion's stages
        verified = self.request(self.bob, "POST", f"{url}/conversions/{bobs['number']}/verify", {"assistant": "github-copilot"})
        self.assertEqual(verified.status, 202, verified.body)
        self.completed(verified.json()["job_execution_id"])
        self.assertTrue((convert.record(ENGAGEMENT, self.repo.slug, bobs["number"]) or {}).get("verification")
                        or list((convert.conversions_dir(ENGAGEMENT, self.repo.slug).parent / "verification").glob("*")))
        anns = self.mine(self.ann_id())[-1]
        other = self.request(self.bob, "POST", f"{url}/conversions/{anns['number']}/verify", {"assistant": "github-copilot"})
        self.assertEqual(other.status, 403, other.body)                      # Ann's, on her machine
        self.assertIn(f"files are on {self.ann[1]}", other.message)

    def test_5_a_new_owner_needs_his_clone_then_gets_a_full_scan_and_the_next_number(self):
        self.change_owners("POST", self.dan_id)
        stopped = self.rescan(self.repo, STAND_IN, who=self.dan)
        self.assertEqual((stopped.status, stopped.code), (409, "CLONE_PATH"), stopped.body)
        self.assertIn(f"recorded on {self.dan[1]}", stopped.message)
        refused = self.request(self.dan, "PUT", f"/api/repositories/{self.repo.id}/scope", {"excluded": [LIB], "mode": STAND_IN}, 0)
        self.assertEqual((refused.status, refused.code), (409, "CLONE_PATH"), refused.body)
        asked = self.request(self.dan, "GET", f"/api/conversion-modes?repository_id={self.repo.id}").json()
        self.assertTrue(asked["asks"])                                       # the mode question, pre-selected
        self.assertEqual(asked["last"]["mode"], AI)
        before = {r["number"]: r.get("supersededBy") for r in convert.records(ENGAGEMENT, self.repo.slug)}
        self.record_clone(self.dan_id, self.dan[1], self.dan_root)
        discoveries = len(self.executions(self.repo))
        self.launched(self.rescan(self.repo, STAND_IN, who=self.dan))
        self.assertEqual(len(self.executions(self.repo)), discoveries + 1)
        dans = self.mine(self.dan_id)
        self.assertEqual(len(dans), 1)
        self.assertEqual((dans[0]["mode"], dans[0]["machine"]), (STAND_IN, self.dan[1]))
        self.assertGreater(dans[0]["number"], max(before))
        after = {r["number"]: r.get("supersededBy") for r in convert.records(ENGAGEMENT, self.repo.slug) if r["number"] in before}
        self.assertEqual(after, before)                                      # nobody else's superseded
        self.assertFalse(self.tab(self.dan)["has_conversion_here"] is False)

    def test_6_deleting_waits_for_no_owner(self):
        url = f"/api/repositories/{self.repo.id}"
        held = self.request(self.admin, "DELETE", url)
        self.assertEqual((held.status, held.code), (409, "HAS_OWNERS"), held.body)
        self.assertIn("An admin removes every owner first", held.message)
        hard = self.request(self.admin, "POST", url + "/deletion", {"confirm": self.repo.name})
        self.assertEqual((hard.status, hard.code), (409, "HAS_OWNERS"), hard.body)
        for user_id in (self.ann_id(), self.dan_id):
            self.change_owners("DELETE", user_id)
        seen = self.request(self.admin, "GET", url).json()
        self.assertEqual((seen["owners"], seen["can_act"]), ([], False))
        for who in (self.ann, self.admin):
            refused = self.rescan(self.repo, AI, who=who)
            self.assertEqual(refused.status, 403, refused.body)
            self.assertIn("has no owner", refused.message)
        removed = [r.summary for r in self.db.query(models.ActivityRecord).filter_by(
            subject_type="repository", subject_id=str(self.repo.id), action="remove repository owner")]
        self.assertTrue(any(s.endswith("it has no owner now, and is read-only until an admin adds one") for s in removed),
                        removed)                                             # the last removal says so
        gone = self.request(self.admin, "DELETE", url)
        self.assertEqual(gone.status, 200, gone.body)


class TheFirstOwnerOfAnOwnerlessRepository(unittest.TestCase):
    """A repository with no owner (registered before sign-in existed) keeps the scope saved for it: the first owner an
    admin adds takes it as their own; a later owner starts with every project (quick)."""

    def test_the_first_owner_takes_the_scope_saved_without_one(self):
        from app.db import SessionLocal
        from app.repositories import owners
        from app.scope import service as scope_service
        from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

        db = SessionLocal()
        self.addCleanup(db.close)
        engagement = CommittedTestEngagement(db)
        self.addCleanup(engagement.remove)
        tag = uuid.uuid4().hex[:6]
        people = [service.create_user(db, login=f"{n}-{tag}", name=n, windows_account=rf"CORP\{n}{tag}", role="developer",
                                      host_names=[f"HOST-{tag}"], password=PASSWORD, must_change_password=False)
                  for n in ("Ann", "Ben")]
        repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Old-{tag}", slug=f"old-{tag}", source_type="local_path",
                                 local_path=f"C:\\old-{tag}", local_path_normalised=f"c:\\old-{tag}", root_folder_name="old",
                                 ingest_status="scanned")
        db.add(repo)
        db.flush()
        db.add(models.ConversionScope(repository_id=repo.id, owner_user_id=None, excluded_projects=["Lib/Lib.csproj"],
                                      saved_by_name="before owners", version=1))
        db.commit()

        def cleanup():
            db.rollback()
            db.query(models.Repository).filter_by(id=repo.id).delete()
            for person in people:
                db.query(models.User).filter_by(id=person.id).delete()
            db.commit()
        self.addCleanup(cleanup)
        owners.add(db, repo, people[0])
        owners.add(db, repo, people[1])
        db.commit()
        self.assertEqual(scope_service.row(db, repo, people[0].id).excluded_projects, ["Lib/Lib.csproj"])
        self.assertIsNone(scope_service.row(db, repo, people[1].id))          # every project


if __name__ == "__main__":
    unittest.main()
