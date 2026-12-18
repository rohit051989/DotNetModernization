"""What each owner has picked (app.results.picked; GET /api/repositories/{id}/scope/picked): the Scope tab's "Picked by
owners", from the database alone.

A repository with two owners, each on their own machine, and four conversions as their machines published them: Ann's 1
(superseded by her 3, when her scope changed) and 3 (in progress: its review started), Bob's 2 (verified, pass) and 4
(prepared, not run, with one project left out). Read through the API as each owner: the rows are grouped by owner and
machine, each with its status in plain words and "as of" (when its machine published it), only the included projects,
and each owner's current conversion for the scope tree's "picked by". No conversion file is read.
"""
import datetime
import unittest
import uuid
from unittest import mock

from sqlalchemy import text

from app import models
from app.auth import service
from app.db import SessionLocal
from app.engine import convert, stages
from app.main import app
from app.results import conversions, picked
from tests.asgi_client import Client
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement
from tests.test_scope_change import PASSWORD, on

APP, LIB, TOOLS = "App/App.csproj", "Lib/Lib.csproj", "Tools/Tools.csproj"


def entry(number: int, owner_id, owner_name: str, host: str, *, state="prepared", included=(), **more) -> dict:
    """A conversion as its machine publishes it (app.results.conversions.local_snapshot), the fields the view reads."""
    return {"number": number, "branch": f"conversion/{number}", "state": state, "mode": "ai-assistant",
            "mode_name": "AI assistant", "owner_user_id": str(owner_id), "owner_name": owner_name, "machine": host,
            "commits_beyond_inputs": 0, "verification": None, "superseded_by": None, "removed": None,
            "prepared_at": f"2026-12-1{number}T09:00:00+00:00", "stages_present": ["review", "conversion"],
            "scope": {"left_out": 0, "included": list(included)}, **more}


class PickedByOwners(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tag = uuid.uuid4().hex[:6]
        cls.ann = (rf"CORP\ann{cls.tag}", f"HOST-A-{cls.tag}", f"ann-{cls.tag}")
        cls.bob = (rf"CORP\bob{cls.tag}", f"HOST-B-{cls.tag}", f"bob-{cls.tag}")
        cls.db = SessionLocal()
        cls.engagement = CommittedTestEngagement(cls.db)
        ids = []
        for (account, host, login), name in ((cls.ann, "Ann"), (cls.bob, "Bob")):
            ids.append(service.create_user(cls.db, login=login, name=name, windows_account=account, role="developer",
                                           host_names=[host], password=PASSWORD, must_change_password=False).id)
        cls.ann_id, cls.bob_id = ids
        cls.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Picked {cls.tag}", slug=f"picked-{cls.tag}",
                                     source_type="local_path", local_path=f"C:/nowhere/picked-{cls.tag}",
                                     local_path_normalised=f"c:/nowhere/picked-{cls.tag}", root_folder_name="picked",
                                     ingest_status="scanned", owner_user_id=cls.ann_id, registered_host=cls.ann[1])
        cls.db.add(cls.repo)
        cls.db.flush()
        for user_id in ids:
            cls.db.add(models.RepositoryOwner(repository_id=cls.repo.id, user_id=user_id))
        ann_host, bob_host = cls.ann[1], cls.bob[1]
        for number, owner, host in ((1, cls.ann_id, ann_host), (2, cls.bob_id, bob_host), (3, cls.ann_id, ann_host),
                                    (4, cls.bob_id, bob_host)):
            cls.db.add(models.RepositoryConversion(
                repository_id=cls.repo.id, number=number, owner_user_id=owner, hostname=host,
                created_at=datetime.datetime(2026, 12, 10 + number, 9, tzinfo=datetime.timezone.utc)))
        superseded = {"number": 3, "reason": "scope changed", "reasons": ["scope"], "by": "Ann", "on": ann_host,
                      "at": "2026-12-13T09:00:00+00:00"}
        cls.published = {
            ann_host: datetime.datetime(2026, 12, 18, 10, tzinfo=datetime.timezone.utc),
            bob_host: datetime.datetime(2026, 12, 18, 11, tzinfo=datetime.timezone.utc),
        }
        cls.db.add(models.ConversionResult(
            repository_id=cls.repo.id, published_host=ann_host, published_at=cls.published[ann_host], last_prepare=None,
            conversions={"entries": [entry(3, cls.ann_id, "Ann", ann_host, included=[APP, LIB]),
                                     entry(1, cls.ann_id, "Ann", ann_host, included=[APP, LIB, TOOLS],
                                           superseded_by=superseded)], "next": {}}))
        cls.db.add(models.ConversionResult(
            repository_id=cls.repo.id, published_host=bob_host, published_at=cls.published[bob_host], last_prepare=None,
            conversions={"entries": [entry(4, cls.bob_id, "Bob", bob_host, included=[APP]),
                                     entry(2, cls.bob_id, "Bob", bob_host, state="verified", commits_beyond_inputs=3,
                                           included=[APP, LIB], verification={"verdict": "pass"})], "next": {}}))
        cls.db.add(models.ConversionStage(repository_id=cls.repo.id, conversion_number=3, stage="review",
                                          status="in_progress"))
        cls.db.add(models.ConversionStage(repository_id=cls.repo.id, conversion_number=2, stage="conversion",
                                          status="completed"))
        cls.db.commit()

    @classmethod
    def tearDownClass(cls):
        cls.db.rollback()
        cls.db.execute(text("delete from repositories where id = :r"), {"r": cls.repo.id})
        for user_id in (cls.ann_id, cls.bob_id):
            cls.db.execute(text("delete from activity_records where user_id = :u"), {"u": user_id})
            cls.db.execute(text("delete from users where id = :u"), {"u": user_id})
        cls.db.commit()
        cls.engagement.remove()
        cls.db.close()

    def read(self, who: tuple) -> dict:
        client = Client(app)
        with on(who[1], who[0]):
            assert client.post("/api/auth/sign-in", {"login": who[2], "password": PASSWORD}).status == 200
            # The database alone: no conversion record, worktree or runbook is read.
            no_files = AssertionError("read a conversion file")
            with mock.patch.object(convert, "records", side_effect=no_files), \
                    mock.patch.object(convert, "here_records", side_effect=no_files), \
                    mock.patch.object(conversions, "local_snapshot", side_effect=no_files):
                answer = client.get(f"/api/repositories/{self.repo.id}/scope/picked")
        self.assertEqual(answer.status, 200, answer.body)
        return answer.json()

    def test_grouped_by_owner_with_each_status_as_of_and_only_the_included_projects(self):
        got = self.read(self.ann)
        groups = [(g["owner_name"], g["machine"], [c["number"] for c in g["conversions"]]) for g in got["owners"]]
        self.assertEqual(groups, [("Ann", self.ann[1], [3, 1]), ("Bob", self.bob[1], [4, 2])])
        rows = {c["number"]: c for g in got["owners"] for c in g["conversions"]}
        self.assertEqual({n: (r["status"]["key"], r["status"]["label"]) for n, r in rows.items()}, {
            1: ("superseded", "superseded by conversion 3"),
            2: ("verified", "verified: pass"),
            3: ("in_progress", "in progress"),
            4: ("prepared", "prepared (not run)"),
        })
        self.assertEqual(rows[1]["status"]["detail"], "scope changed")
        self.assertEqual(rows[1]["status"]["by"], 3)
        self.assertEqual(rows[2]["verdict"], "pass")
        self.assertEqual([(s["stage"], s["status"]) for s in rows[3]["stages"]], [("review", "in_progress"), ("conversion", "waiting")])
        self.assertEqual([(s["stage"], s["status"]) for s in rows[2]["stages"]], [("review", "waiting"), ("conversion", "completed")])
        # "As of": when its owner's machine last published it.
        for number, host in ((1, self.ann[1]), (3, self.ann[1]), (2, self.bob[1]), (4, self.bob[1])):
            self.assertEqual(datetime.datetime.fromisoformat(rows[number]["as_of"]), self.published[host], number)
        self.assertTrue(rows[4]["created_at"].startswith("2026-12-14"))
        # Only the projects included in each conversion's scope; Bob's 4 left Lib out.
        self.assertEqual(rows[4]["projects"], [APP])
        self.assertEqual(rows[1]["projects"], [APP, LIB, TOOLS])

    def test_each_owners_current_conversion_for_the_tree_and_who_is_reading(self):
        as_ann, as_bob = self.read(self.ann), self.read(self.bob)
        # Ann's newest that counts is 3 (1 is superseded); Bob's is 4. The same for every reader.
        current = [(c["owner_name"], c["number"], c["projects"]) for c in as_ann["current"]]
        self.assertEqual(current, [("Bob", 4, [APP]), ("Ann", 3, [APP, LIB])])
        self.assertEqual(as_bob["current"], as_ann["current"])
        self.assertEqual(as_ann["viewer_user_id"], str(self.ann_id))
        self.assertEqual(as_bob["viewer_user_id"], str(self.bob_id))


class Statuses(unittest.TestCase):
    """The status words, and an extension's mode's card status, from what is recorded."""

    def listed(self, **status):
        return [{"stage": s, "name": s, "status": status.get(s, stages.WAITING), "updatedBy": None}
                for s in ("review", "conversion")]

    def test_removed_converted_and_a_skip_alone_is_not_started(self):
        self.assertEqual(picked.status({"state": "removed", "removed": {"by": "Ann"}}, [])["key"], picked.REMOVED)
        converted = picked.status({"state": "run", "commits_beyond_inputs": 2}, self.listed())
        self.assertEqual((converted["key"], converted["detail"]), (picked.CONVERTED, "2 commits beyond its inputs"))
        self.assertEqual(picked.status({"state": "prepared"}, self.listed(review="skipped"))["key"], picked.PREPARED)
        self.assertEqual(picked.status({"state": "prepared"}, self.listed(review="completed"))["key"], picked.IN_PROGRESS)
        self.assertEqual(picked.status(None, [])["key"], picked.UNPUBLISHED)

    def test_an_extensions_mode_reads_its_cards_status(self):
        base = {"state": "prepared", "mode": "extension-x", "extensions": [{"id": "extension-x", "started": None, "check": None}]}
        with mock.patch("app.engine.modes.is_extension", side_effect=lambda m: m == "extension-x"):
            self.assertEqual(picked.extension_status(base, self.listed()), "waiting")
            self.assertEqual(picked.status(base, self.listed())["key"], picked.PREPARED)
            started = {**base, "extensions": [{"id": "extension-x", "started": "2026-12-18T09:00:00+00:00", "check": None}]}
            self.assertEqual(picked.extension_status(started, self.listed()), "in progress")
            self.assertEqual(picked.status(started, self.listed())["key"], picked.IN_PROGRESS)
            checked = {**base, "extensions": [{"id": "extension-x", "check": {"passed": False}}]}
            self.assertEqual(picked.extension_status(checked, self.listed()), "checked, with problems")
            self.assertEqual(picked.extension_status(base, self.listed(conversion="skipped")), "skipped")

    def test_created_is_the_earlier_of_its_numbers_allocation_and_its_preparation(self):
        at = lambda day: datetime.datetime(2026, 12, day, 9, tzinfo=datetime.timezone.utc)   # noqa: E731
        late_number = models.RepositoryConversion(created_at=at(19))       # numbered when next published
        self.assertEqual(picked.created(late_number, {"prepared_at": at(2).isoformat()}), at(2).isoformat())
        refreshed = models.RepositoryConversion(created_at=at(2))         # prepared again later
        self.assertEqual(picked.created(refreshed, {"prepared_at": at(19).isoformat()}), at(2).isoformat())
        self.assertIsNone(picked.created(None, None))

    def test_a_record_from_before_lists_the_projects_its_own_solution_builds(self):
        old = {"scope": {"keptProjects": [{"path": LIB}, {"path": APP}], "notConverted": [{"path": "Etl/Etl.dtproj"}]}}
        self.assertEqual(conversions.included_projects(old), [APP, "Etl/Etl.dtproj", LIB])
        self.assertEqual(conversions.included_projects({"scope": {"included": [APP]}}), [APP])


class ScopeTabOfAnOwnerlessRepository(unittest.TestCase):
    """The Scope tab of a repository with no owner, whose conversions are from before owners: what a save would do is
    said, never a server error (it failed reading the latest conversion, 2026-12-19)."""

    def test_the_note_names_the_conversion_a_save_would_supersede(self):
        from app.routers import scope as scope_router

        repository = models.Repository(id=uuid.uuid4(), engagement_id=TEST_ENGAGEMENT_ID, slug="ownerless")
        with mock.patch.object(scope_router, "_acting", return_value=(None, None, True)), \
                mock.patch.object(convert, "records", return_value=[{"number": 3}]), \
                mock.patch.object(convert, "owner_records", return_value=[{"number": 2}, {"number": 3}]), \
                mock.patch("app.engine.numbers.next_number", return_value=4):
            out = scope_router._on_save(mock.Mock(), repository)
        self.assertEqual((out.prepares, out.supersedes), (4, 3))
        self.assertIn("your conversion 3 is kept as it is", out.note)
        self.assertIn("you have no clone of this repository recorded on this machine", out.note)
