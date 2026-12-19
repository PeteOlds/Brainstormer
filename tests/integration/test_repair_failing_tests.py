"""REQ.139: failed generated-app tests can queue a code repair preview."""

import uuid
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import (
    IdeaTest,
    InstanceBuildTarget,
    PromptRun,
    SecondaryActionResult,
    TestStatus,
)
from tests.integration.test_build import (
    grant,
    login,
    make_instance,
    make_user,
    seed_idea,
)


def _setup(app, client):
    with app.app_context():
        inst = make_instance(281, "Test repair")
        admin = make_user("test-repair@t.test")
        grant(admin, inst, "INSTANCE_ADMIN")
        idea = seed_idea(db, inst.id, email="test-repair-owner@t.test", status="SHIP")
        target = InstanceBuildTarget(
            instance_id=inst.id,
            name="repair-target",
            path=str(app.config.get("OPENCODE_BUILD_ROOTS", "/tmp")),
        )
        db.session.add(target)
        db.session.flush()
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="qwen2.5-coder:7b-instruct",
                provider_used="ollama",
                result_data={
                    "written": True,
                    "build_stage": 1,
                    "target_id": str(target.id),
                    "files": [{"path": "src/app.py", "content": "print('ok')"}],
                },
                version=2,
                is_current=True,
            )
        )
        db.session.add(
            IdeaTest(
                idea_id=idea.id,
                instance_id=inst.id,
                name="POST /upload returns a valid response",
                test_type="INTEGRATION",
                status=TestStatus.FAILED,
                last_run_output="POST /upload -> 400 (expected 2xx)",
            )
        )
        db.session.commit()
        headers = login(client, "test-repair@t.test", inst.id)
        return str(idea.id), str(target.id), headers


def test_repair_failing_tests_queues_code_run(app, client):
    idea_id, target_id, headers = _setup(app, client)
    with patch("app.tasks.enqueue_generation") as enqueue:
        enqueue.return_value = type("R", (), {"id": "job-r139"})()
        with app.app_context():
            res = client.post(f"/api/v1/ideas/{idea_id}/tests/repair", headers=headers)
            assert res.status_code == 202, res.get_json()
            data = res.get_json()["data"]
            assert data["job_id"] == "job-r139"
            run = db.session.get(PromptRun, uuid.UUID(data["run_id"]))
            assert run.action_type == "BUILD_CODE"
            assert run.triggered_by == "test-repair"
            assert run.queue == "code"
        kwargs = enqueue.call_args.kwargs
        assert kwargs["queue"] == "code"
        extra = enqueue.call_args.args[2]["extra_context"]
        assert extra["repair_failure_kind"] == "test_failure"
        assert "POST /upload" in extra["repair_feedback"]
        assert "400 (expected 2xx)" in extra["repair_feedback"]
        assert "do not rewrite the test definitions" in extra["repair_feedback"]


def test_repair_failing_tests_requires_failed_tests(app, client):
    with app.app_context():
        inst = make_instance(282, "No failures")
        admin = make_user("no-fail@t.test")
        grant(admin, inst, "INSTANCE_ADMIN")
        idea = seed_idea(db, inst.id, email="no-fail-owner@t.test", status="SHIP")
        db.session.commit()
        headers = login(client, "no-fail@t.test", inst.id)
        res = client.post(f"/api/v1/ideas/{idea.id}/tests/repair", headers=headers)
        assert res.status_code == 400
        assert "No failed tests" in res.get_json()["message"]


def test_repair_failing_tests_caps_after_three_attempts(app, client):
    """REQ.140: stop the loop after three test-repair generations."""
    idea_id, _, headers = _setup(app, client)
    with app.app_context():
        for _ in range(3):
            db.session.add(
                PromptRun(
                    idea_id=uuid.UUID(idea_id),
                    action_type="BUILD_CODE",
                    triggered_by="test-repair",
                    status="SUCCESS",
                    job_type="ai",
                )
            )
        db.session.commit()
        res = client.post(f"/api/v1/ideas/{idea_id}/tests/repair", headers=headers)
        assert res.status_code == 409, res.get_json()
        assert "Three repair attempts" in res.get_json()["message"]
