"""Verification records the outcome of the written build, not model prose."""

from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import SecondaryActionResult
from tests.integration.test_build import make_instance, seed_idea, seed_target

SPEC = {
    "workdir": "/tmp/app",
    "health_url": "http://127.0.0.1:9999/",
    "open_url": "http://127.0.0.1:9999/",
    "log_path": "/tmp/missing-build-verification.log",
}


def _written_build(celery_app):
    with celery_app.app_context():
        inst = make_instance(96, "Verify")
        idea = seed_idea(db, inst.id, email="verify@t.test", status="SHIP")
        target = seed_target(inst.id, name="verify-repo", path="/tmp")
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="test",
                provider_used="ollama",
                result_data={
                    "written": True,
                    "files": [],
                    "runbook": {"run_argv": ["true"]},
                },
                is_current=True,
                version=1,
                target_id=str(target.id),
            )
        )
        db.session.commit()
        return str(idea.id), str(target.id)


def test_verify_build_records_healthy(celery_app):
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(SPEC, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run") as start,
            patch("app.services.runner.poll_health", return_value=True),
        ):
            assert verify_build.run(idea_id, target_id) == "healthy"
        assert start.called
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        assert row.result_data["verification"]["state"] == "healthy"


def test_verify_build_records_failed(celery_app):
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(SPEC, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run"),
            patch("app.services.runner.poll_health", return_value=False),
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        assert row.result_data["verification"]["state"] == "failed"
        assert row.result_data["verification"]["message"]


def test_verify_build_records_failure_when_spec_derivation_raises(celery_app):
    """BUG.115 slice 2: an exception deriving the spec must still record
    a failed verification, never strand the row at 'starting'."""
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        with patch(
            "app.services.instance_helpers._spec_from_build_version",
            side_effect=RuntimeError("legacy spec exploded"),
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        verification = row.result_data["verification"]
        assert verification["state"] == "failed"
        assert "legacy spec exploded" in verification["message"]
