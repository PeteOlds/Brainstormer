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


def test_verify_failure_queues_boot_repair_once(celery_app):
    """BUG.115 slice 3: a deps-class failure queues one repair preview
    with the boot feedback; a second verify does not queue another."""
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(
                    None,
                    "",
                    "ModuleNotFoundError: No module named 'flask_cors'",
                ),
            ),
            patch("app.services.idea_helpers._enqueue_action") as enqueue,
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
            args, kwargs = enqueue.call_args
            assert args[1] == "BUILD_CODE"
            extra = args[2] if len(args) > 2 else kwargs.get("extra")
            assert "flask_cors" in extra["repair_feedback"]
            assert extra["repair_failure_kind"] == "missing_module"
            assert kwargs.get("triggered_by") == "auto-repair"

            # Second verify of the same version must not re-queue.
            assert verify_build.run(idea_id, target_id) == "failed"
            assert enqueue.call_count == 1

        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        assert row.result_data["verification"].get("repair_attempted") is True


def test_verify_missing_config_queues_boot_repair(celery_app):
    """BUG.119: SQLALCHEMY_DATABASE_URI failure is repairable-kind and
    queues exactly one repair preview with the boot feedback."""
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(
                    None,
                    "",
                    "RuntimeError: Either 'SQLALCHEMY_DATABASE_URI' or "
                    "'SQLALCHEMY_BINDS' must be set.",
                ),
            ),
            patch("app.services.idea_helpers._enqueue_action") as enqueue,
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
            assert enqueue.call_count == 1
            args, kwargs = enqueue.call_args
            extra = args[2]
            assert extra["repair_failure_kind"] == "missing_config"
            assert "SQLALCHEMY_DATABASE_URI" in extra["repair_feedback"]


def test_verify_bad_dependency_queues_boot_repair(celery_app):
    """BUG.121: pip resolution failures are repairable-kind and queue
    one repair preview with the pip output as feedback."""
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(
                    None,
                    "",
                    "Setup failed: ERROR: No matching distribution found "
                    "for osqlite>=3.41.0",
                ),
            ),
            patch("app.services.idea_helpers._enqueue_action") as enqueue,
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
            assert enqueue.call_count == 1
            _args, kwargs = enqueue.call_args
            extra = _args[2]
            assert extra["repair_failure_kind"] == "bad_dependency"
            assert "osqlite" in extra["repair_feedback"]


def test_healthy_verification_enqueues_one_auto_test_run(celery_app):
    """BUG.122: verification success enqueues a single auto-verify test run."""
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(SPEC, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run"),
            patch("app.services.runner.poll_health", return_value=True),
            patch("app.tasks.test_tasks.run_idea_tests.apply_async") as enqueued,
        ):
            assert verify_build.run(idea_id, target_id) == "healthy"
            assert enqueued.call_count == 1
            assert enqueued.call_args.kwargs["queue"] == "default"
            assert enqueued.call_args.kwargs["kwargs"] == {
                "triggered_by": "auto-verify"
            }
        # A second verify of the same version does not re-enqueue.
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(SPEC, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run"),
            patch("app.services.runner.poll_health", return_value=True),
            patch("app.tasks.test_tasks.run_idea_tests.apply_async") as enqueued,
        ):
            # Simulate the recorded run from the first call.
            from app.extensions import db
            from app.models.idea_test import TestRun, TestRunStatus

            db.session.add(
                TestRun(
                    idea_id=idea_id,
                    status=TestRunStatus.COMPLETED,
                    triggered_by="auto-verify",
                    message="done",
                )
            )
            db.session.commit()
            assert verify_build.run(idea_id, target_id) == "healthy"
            assert enqueued.call_count == 0
