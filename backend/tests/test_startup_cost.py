"""What a backend's start costs (milestone 1 of the performance plan): git is asked as little as possible, what the
database depends on is read only where it is compared, the data check of registered repositories runs after the
start, and the start says where its time went. No database: the version functions are given what they would read."""
import datetime
import logging
import unittest
from unittest import mock

from app import main, platform_version
from app.experiment import instrument

COMMIT = "a" * 40
RECORD = {"commit": COMMIT, "committedAt": "2026-10-01T12:00:00Z"}


class OneAnswerPerProcess(unittest.TestCase):
    def setUp(self):
        platform_version._own_repository.cache_clear()
        self.addCleanup(platform_version._own_repository.cache_clear)

    def test_the_question_is_asked_of_git_once(self):
        with mock.patch.object(instrument, "source_record", return_value=None), \
                mock.patch.object(instrument, "location", return_value={"kind": "repository"}) as asked:
            self.assertTrue(platform_version._own_repository())
            self.assertTrue(platform_version._own_repository())
            self.assertTrue(platform_version._own_repository())
        self.assertEqual(asked.call_count, 1)

    def test_a_source_record_answers_it_without_git(self):
        with mock.patch.object(instrument, "source_record", return_value=RECORD), \
                mock.patch.object(instrument, "location", side_effect=AssertionError("git was asked")):
            self.assertFalse(platform_version._own_repository())

    def test_a_folder_of_someone_elses_repository_is_not_ours(self):
        with mock.patch.object(instrument, "source_record", return_value=None), \
                mock.patch.object(instrument, "location", return_value={"kind": "subfolder"}):
            self.assertFalse(platform_version._own_repository())


class ThisCopysVersion(unittest.TestCase):
    def setUp(self):
        platform_version._own_repository.cache_clear()
        self.addCleanup(platform_version._own_repository.cache_clear)

    def test_an_installation_runs_no_git_and_reads_no_fingerprint(self):
        with mock.patch.object(instrument, "source_record", return_value=RECORD), \
                mock.patch.object(instrument, "_git", side_effect=AssertionError("git was run")), \
                mock.patch.object(platform_version, "fingerprint", side_effect=AssertionError("fingerprint was read")):
            mine = platform_version.local(with_fingerprint=False)
        self.assertEqual(mine.commit, COMMIT)
        self.assertEqual(mine.committed_at, datetime.datetime(2026, 10, 1, 12, 0, tzinfo=datetime.timezone.utc))
        self.assertIsNone(mine.fingerprint)

    def test_the_fingerprint_is_still_read_when_asked_for(self):
        # What the admin's bootstrap records (`record`) and the commands read: unchanged.
        with mock.patch.object(instrument, "source_record", return_value=RECORD), \
                mock.patch.object(platform_version, "fingerprint", return_value={"seed": "x"}):
            self.assertEqual(platform_version.local().fingerprint, {"seed": "x"})

    def test_our_own_repository_runs_one_git_command_for_the_commit_and_its_date(self):
        shown = f"{COMMIT}\n2026-10-02T09:30:00+05:30\n"
        with mock.patch.object(instrument, "source_record", return_value=None), \
                mock.patch.object(platform_version, "_own_repository", return_value=True), \
                mock.patch.object(instrument, "_git", return_value=shown) as git:
            mine = platform_version.local(with_fingerprint=False)
        self.assertEqual(git.call_count, 1)
        self.assertEqual(mine.commit, COMMIT)
        self.assertEqual(mine.committed_at.utcoffset(), datetime.timedelta(hours=5, minutes=30))

    def test_a_folder_with_no_record_of_our_commit_has_none(self):
        with mock.patch.object(instrument, "source_record", return_value=None), \
                mock.patch.object(platform_version, "_own_repository", return_value=False), \
                mock.patch.object(instrument, "_git", side_effect=AssertionError("git was run")):
            self.assertIsNone(platform_version.local().commit)

    def test_the_start_reads_the_fingerprint_only_where_it_is_compared(self):
        for own, expected in ((True, True), (False, False)):
            with self.subTest(own_repository=own), \
                    mock.patch.object(platform_version, "_own_repository", return_value=own), \
                    mock.patch.object(platform_version, "local", return_value=platform_version.Version(COMMIT)) as read, \
                    mock.patch.object(platform_version, "database", return_value=platform_version.Version(COMMIT)), \
                    mock.patch("app.db.SessionLocal"):
                platform_version.check_at_start()
            read.assert_called_once_with(with_fingerprint=expected)


class TheStart(unittest.TestCase):
    def test_the_data_check_runs_after_the_start_in_its_own_thread(self):
        with mock.patch.object(main, "_report_existing_data") as report:
            thread = main._report_existing_data_in_background()
            thread.join(5)
        report.assert_called_once_with()
        self.assertTrue(thread.daemon)

    def test_the_start_says_where_its_time_went(self):
        main._startup_steps[:] = [("version check", 0.4), ("heartbeat", 0.1)]
        self.addCleanup(main._startup_steps.clear)
        with self.assertLogs("uvicorn.error", level=logging.INFO) as logged:
            main._startup_log(loading=9.0, running=0.5)
        line = logged.records[0].getMessage()
        self.assertIn("Startup took 9.5 s", line)
        self.assertIn("loading the application 9.0 s", line)
        self.assertIn("version check 0.4 s, heartbeat 0.1 s", line)


if __name__ == "__main__":
    unittest.main()
