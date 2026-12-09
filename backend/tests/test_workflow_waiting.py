"""A step that waits for something outside the platform (app.workflow.waiting; docs/38-PATH-CLASSIFICATION.md Part F):
the execution pauses WAITING, not ended, and continues in the same execution once the step is resolved."""
import types as pytypes
import unittest
from unittest import mock

from app.workflow import waiting
from app.workflow.contract import StepResult
from app.workflow.runtime import executor


class WaitingTests(unittest.TestCase):
    def test_a_waiting_step_pauses_the_execution(self):
        self.assertEqual(executor._resolve_batch_status("WAITING", "fail", "stop"), ("WAITING", True))

    def test_a_resolved_step_completes_and_its_outputs_are_recorded(self):
        db = mock.MagicMock()
        job = pytypes.SimpleNamespace(batch_status="WAITING")
        step = pytypes.SimpleNamespace(batch_status="WAITING")
        result = StepResult(exit_status="COMPLETED", exit_message="Imported: 4 LOGGING",
                            metrics={"read_count": 4, "write_count": 4, "skip_count": 0, "commit_count": 1})
        with mock.patch.object(executor, "_register_artifacts") as register:
            self.assertTrue(waiting.finish(db, job, step, result))
        self.assertEqual((step.batch_status, step.exit_message, step.write_count), ("COMPLETED", "Imported: 4 LOGGING", 4))
        self.assertIsNotNone(step.ended_at)
        self.assertEqual(job.batch_status, "WAITING")                      # continued by the caller, not ended
        register.assert_not_called()                                       # no outputs in this result

    def test_a_failed_resolution_fails_the_execution(self):
        db = mock.MagicMock()
        job = pytypes.SimpleNamespace(batch_status="WAITING")
        step = pytypes.SimpleNamespace(batch_status="WAITING")
        self.assertFalse(waiting.finish(db, job, step, StepResult(exit_status="FAILED", exit_message="gone")))
        self.assertEqual((step.batch_status, job.batch_status, job.exit_message), ("FAILED", "FAILED", "gone"))
        self.assertIsNotNone(job.ended_at)

    def test_a_still_waiting_step_changes_nothing_and_a_resolved_one_continues_the_same_execution(self):
        job = pytypes.SimpleNamespace(id="job-1")
        step = pytypes.SimpleNamespace(step_name="path-category-llm")
        db = mock.MagicMock()
        db.query.return_value.filter_by.return_value.all.return_value = [job]
        answers = iter([None, StepResult(exit_status="COMPLETED", exit_message="done")])
        with mock.patch.object(executor, "ensure_local"), \
                mock.patch.object(waiting, "waiting_step", return_value=step), \
                mock.patch.object(waiting, "_poll_function", return_value=lambda *_: next(answers)), \
                mock.patch.object(waiting, "finish", return_value=True) as finish, \
                mock.patch.object(waiting, "continue_execution") as go_on:
            self.assertEqual(waiting.check(db), [])
            finish.assert_not_called()
            self.assertEqual(waiting.check(db), ["job-1"])
        go_on.assert_called_once_with(db, job)


class RepositoryPageWhileWaiting(unittest.TestCase):
    """The repository page says the latest scan is paused (amber), neither completed nor failed (2 Dec review)."""

    def test_a_paused_latest_scan_is_reported_with_its_step_and_message_and_nothing_otherwise(self):
        import datetime
        import uuid

        from app.results import last_scan

        execution = pytypes.SimpleNamespace(id=uuid.uuid4(), batch_status="WAITING", exit_message=None,
                                            started_at=None, created_at=datetime.datetime(2026, 12, 2))
        step = pytypes.SimpleNamespace(step_name="path-category-llm", batch_status="WAITING",
                                       exit_message="Waiting for the LLM category mapping of 15 path(s)\nmore",
                                       started_at=datetime.datetime(2026, 12, 2, 11))
        done = pytypes.SimpleNamespace(step_name="test-coverage-assessment", batch_status="COMPLETED")
        with mock.patch.object(last_scan.runtime, "list_executions", return_value=[execution]), \
                mock.patch.object(last_scan.runtime, "get_step_executions", return_value=[done, step]):
            waiting = last_scan.waiting_scan(None, uuid.uuid4())
        self.assertEqual((waiting["step"], waiting["message"], waiting["since"]),
                         ("path-category-llm", "Waiting for the LLM category mapping of 15 path(s)",
                          datetime.datetime(2026, 12, 2, 11)))
        execution.batch_status = "COMPLETED"
        with mock.patch.object(last_scan.runtime, "list_executions", return_value=[execution]):
            self.assertIsNone(last_scan.waiting_scan(None, uuid.uuid4()))
