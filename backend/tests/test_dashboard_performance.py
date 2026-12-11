"""Query counts and output for the dashboard's repository rows and execution lists."""
import datetime
import uuid
from unittest import mock

from sqlalchemy import event, insert

from app import models
from app.auth import actor, machine
from app.routers import dashboard, repositories
from app.repositories import service as repository_service
from app.workflow.runtime import service as runtime
from tests.test_item_detection import DetectionTestCase


class DashboardQueries(DetectionTestCase):
    def setUp(self):
        super().setUp()
        self.engagement_id = f"t-dashboard-{uuid.uuid4().hex}"
        self.db.add(models.Engagement(id=self.engagement_id, client_name="Test dashboard",
                                      target_platform="Linux / OpenShift Container Platform 4",
                                      default_posture="lift-and-shift"))
        self.db.flush()
        definition = self.db.query(models.WfJobDefinition).filter_by(
            job_name="phase0-repository-discovery", is_active=True).one()
        self.execution_ids = []
        for n in range(20):
            tag = uuid.uuid4().hex
            repo = models.Repository(engagement_id=self.engagement_id, name=f"t-{tag}", root_folder_name=f"t-{tag}",
                                     slug=f"t-{tag}", local_path=f"C:\\t-{tag}", local_path_normalised=f"c:\\t-{tag}",
                                     source_type="local_path", ingest_status="scanned")
            self.db.add(repo)
            self.db.flush()
            instance = models.WfJobInstance(job_name="phase0-repository-discovery", job_key=tag,
                                            parameters={"engagement_id": self.engagement_id, "repository_id": str(repo.id)})
            self.db.add(instance)
            self.db.flush()
            execution = models.WfJobExecution(job_instance_id=instance.id, job_definition_id=definition.id,
                                              execution_number=1, batch_status="COMPLETED", exit_status="COMPLETED",
                                              engine_version="test",
                                              created_at=datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
                                              + datetime.timedelta(seconds=n))
            self.db.add(execution)
            self.db.flush()
            self.db.add(models.WfStepExecution(job_execution_id=execution.id, step_name="repository-ingest",
                                               step_version="1.0.0", batch_status="COMPLETED", exit_status="COMPLETED"))
            self.execution_ids.append(execution.id)
        self.db.flush()

    def counted(self, fn):
        statements = []
        connection = self.db.connection()

        def capture(_conn, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", capture)
        try:
            result = fn()
        finally:
            event.remove(connection, "before_cursor_execute", capture)
        return result, statements

    def test_repository_rows_are_batched_and_keep_progress(self):
        self.db.expire_all()
        result, statements = self.counted(lambda: dashboard.get_dashboard_repositories(
            self.engagement_id, ingest_status=None, discovery_status=None, q=None, sort=None, db=self.db))
        rows = [r for r in result.repositories if r.latest_execution and
                uuid.UUID(r.latest_execution.job_execution_id) in self.execution_ids]
        self.assertEqual(len(rows), 20)
        self.assertTrue(all(r.latest_execution.steps_completed == 1 and len(r.latest_execution.steps) == 1 for r in rows))
        self.assertLess(len(statements), 10, statements)

    def test_latest_discovery_includes_repositories_with_older_runs_beyond_the_first_thousand(self):
        execution = self.db.get(models.WfJobExecution, self.execution_ids[0])
        self.db.execute(insert(models.WfJobExecution), [
            {"id": uuid.uuid4(), "job_instance_id": execution.job_instance_id,
             "job_definition_id": execution.job_definition_id, "execution_number": n + 2,
             "batch_status": "COMPLETED", "engine_version": "test",
             "created_at": datetime.datetime(2027, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(seconds=n)}
            for n in range(1001)
        ])
        latest, statements = self.counted(lambda: dashboard._latest_discovery_by_repository(self.db, self.engagement_id))
        self.assertEqual(len(latest), 20)
        self.assertIn(self.execution_ids[-1], {e.id for e in latest.values()})
        self.assertEqual(len(statements), 1)

    def test_execution_list_matches_individual_responses_in_bounded_queries(self):
        executions = self.db.query(models.WfJobExecution).filter(models.WfJobExecution.id.in_(self.execution_ids)).all()
        expected = [runtime.to_execution_out(self.db, execution).model_dump() for execution in executions]
        self.db.expire_all()
        executions = self.db.query(models.WfJobExecution).filter(models.WfJobExecution.id.in_(self.execution_ids)).all()
        result, statements = self.counted(lambda: runtime.to_execution_outs(self.db, executions))
        self.assertEqual([out.model_dump() for out in result], expected)
        self.assertLess(len(statements), 10, statements)

    def test_repository_list_preserves_ownership_and_clone_paths_in_bounded_queries(self):
        user = self.db.query(models.User).first()
        self.assertIsNotNone(user)
        repos = repository_service.list_repositories(self.db, self.engagement_id)
        for repo in repos:
            repo.owner_user_id = user.id
            repo.registered_host = "OTHER-HOST"
        self.db.add(models.RepositoryClone(repository_id=repos[0].id, user_id=user.id,
                                           hostname="MY-HOST", local_path="C:\\my-clone"))
        self.db.flush()
        person = actor.of(user, "MY-HOST")
        token = actor.set_current(person)
        try:
            with mock.patch.object(machine, "hostname", return_value="MY-HOST"):
                expected = [repositories._repository_out(self.db, repo).model_dump() for repo in repos]
                self.db.expire_all()
                result, statements = self.counted(lambda: repositories.list_repositories(
                    self.engagement_id, include_deleted=False, ingest_status=None, criticality=None,
                    retirement_status=None, q=None, tech_stack=None, db=self.db))
                self.assertEqual([row.model_dump() for row in result], expected)
                self.assertLess(len(statements), 6, statements)
        finally:
            actor.reset(token)
