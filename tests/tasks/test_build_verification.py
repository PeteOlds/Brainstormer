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
            kwargs = enqueued.call_args.kwargs["kwargs"]
            assert kwargs["triggered_by"] == "auto-verify"
            assert kwargs["build_version_id"]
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


def test_start_validates_and_rewrites_conflicting_port(celery_app, tmp_path):
    """BUG.132: every start validates the app's real port; a conflict
    (Brainstormer owns 8000) rewrites source, argv and health URL."""
    from app.tasks.supervision_tasks import verify_build

    source = tmp_path / "app.py"
    source.write_text("app.run(host='0.0.0.0', port=8000)\n")
    spec = {
        "workdir": str(tmp_path),
        "run_argv": ["python3", str(source)],
        "health_url": "http://127.0.0.1:8000/",
        "open_url": "http://127.0.0.1:8000/",
        "log_path": str(tmp_path / "app.log"),
    }
    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        from app.extensions import db
        from app.models import Idea, ManagedApp

        app_row = ManagedApp.query.filter_by(idea_id=idea_id).first()
        if app_row is None:
            app_row = ManagedApp(
                instance_id=db.session.get(Idea, idea_id).instance_id,
                idea_id=idea_id,
                state="stopped",
            )
            db.session.add(app_row)
        app_row.spec = spec
        app_row.health_url = spec["health_url"]
        app_row.open_url = spec["open_url"]
        db.session.commit()

        with (
            patch("app.services.build_service.port_in_use", return_value=True),
            patch(
                "app.services.build_service.allocate_port",
                return_value=(8001, True),
            ),
            patch("app.services.runner.get_runner") as get_runner,
        ):
            get_runner.return_value.start.return_value = {
                "pid": 4242,
                "pids": [4242],
            }
            from app.tasks.supervision_tasks import start_managed_app

            start_managed_app.run(str(app_row.id), None)
        db.session.expire_all()
        app_row = ManagedApp.query.filter_by(idea_id=idea_id).first()
        assert app_row.port == 8001
        assert "port=8001" in source.read_text()
        assert "8001" in (app_row.health_url or "")
        assert "in use" in (app_row.spec or {}).get("port_note", "").lower()


def test_start_with_stored_busy_port_moves_instead_of_failing(celery_app, tmp_path):
    """BUG.143: a stopped app whose recorded port is busy must be moved
    to a free port, not failed by a stale early conflict check."""
    from app.tasks.supervision_tasks import start_managed_app

    source = tmp_path / "app.py"
    source.write_text("app.run(host='0.0.0.0', port=5000)\n")
    spec = {
        "workdir": str(tmp_path),
        "run_argv": ["python3", str(source)],
        "health_url": "http://127.0.0.1:5000/",
        "open_url": "http://127.0.0.1:5000/",
        "log_path": str(tmp_path / "app.log"),
    }
    idea_id, _target_id = _written_build(celery_app)
    with celery_app.app_context():
        from app.extensions import db
        from app.models import Idea, ManagedApp

        app_row = ManagedApp(
            instance_id=db.session.get(Idea, idea_id).instance_id,
            idea_id=idea_id,
            state="stopped",
            port=5000,
            spec=spec,
            health_url=spec["health_url"],
            open_url=spec["open_url"],
        )
        db.session.add(app_row)
        db.session.commit()
        with (
            patch("app.services.build_service.port_in_use", return_value=True),
            patch(
                "app.services.build_service.allocate_port",
                return_value=(5001, True),
            ),
            patch("app.services.runner.get_runner") as get_runner,
        ):
            get_runner.return_value.status.return_value = {
                "state": "stopped",
                "pid": None,
            }
            get_runner.return_value.start.return_value = {
                "pid": 9191,
                "pids": [9191],
            }
            start_managed_app.run(str(app_row.id), None)
        db.session.expire_all()
        app_row = ManagedApp.query.filter_by(idea_id=idea_id).first()
        assert app_row.state == "running"
        assert app_row.port == 5001
        assert "port=5001" in source.read_text()
        assert "5001" in (app_row.health_url or "")


def test_verification_not_healthy_when_managed_app_failed(celery_app, tmp_path):
    """BUG.143: another app answering the same URL must not mark this one healthy."""
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        from app.extensions import db
        from app.models import Idea, ManagedApp, SecondaryActionResult

        app_row = ManagedApp(
            instance_id=db.session.get(Idea, idea_id).instance_id,
            idea_id=idea_id,
            state="stopped",
            port=5000,
            health_url="http://127.0.0.1:5000/",
            open_url="http://127.0.0.1:5000/",
        )
        db.session.add(app_row)
        db.session.commit()
        build = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE", is_current=True
        ).first()
        build.result_data = {
            **(build.result_data or {}),
            "port": 5000,
            "app_url": "http://127.0.0.1:5000",
        }
        db.session.commit()
        with (
            patch("app.services.runner.poll_health", return_value=True),
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(
                    {
                        "workdir": str(tmp_path),
                        "run_argv": ["python3", str(tmp_path / "app.py")],
                        "health_url": "http://127.0.0.1:5000/",
                        "open_url": "http://127.0.0.1:5000/",
                        "log_path": str(tmp_path / "app.log"),
                    },
                    "python3 app.py",
                    None,
                ),
            ),
            patch(
                "app.tasks.supervision_tasks.start_managed_app.run",
                side_effect=lambda app_id, run_id: _fail_row(app_id),
            ),
            patch("app.tasks.supervision_tasks._maybe_queue_boot_repair"),
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
        db.session.expire_all()
        build = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE", is_current=True
        ).first()
        assert ((build.result_data or {}).get("verification") or {}).get(
            "state"
        ) == "failed"


def _fail_row(app_id):
    from app.extensions import db
    from app.models import ManagedApp

    row = db.session.get(ManagedApp, __import__("uuid").UUID(str(app_id)))
    if row is not None:
        row.state = "failed"
        row.last_error = "The app exited immediately."
        db.session.commit()


def _screen_build(celery_app):
    """A written build with a Design that describes one screen."""
    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        db.session.add(
            SecondaryActionResult(
                idea_id=idea_id,
                action_type="DESIGN_DOC",
                model_used="test",
                provider_used="ollama",
                result_data={
                    "screen_specs": [{"name": "Ports", "purpose": "List ports"}]
                },
                is_current=True,
                version=1,
            )
        )
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        row.result_data = {
            **row.result_data,
            "files": [
                {
                    "path": "src/app.py",
                    "content": (
                        "from flask import Flask, render_template\n"
                        "app = Flask(__name__)\n"
                        "@app.route('/ports')\n"
                        "def ports():\n"
                        "    return render_template('ports.html')\n"
                    ),
                }
            ],
        }
        db.session.commit()
    return idea_id, target_id


def test_verify_build_fails_when_designed_screen_is_missing(celery_app):
    """REQ.145: a healthy root is not proof the designed page works."""
    import urllib.error

    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _screen_build(celery_app)
    with celery_app.app_context():
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(SPEC, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run"),
            patch("app.services.runner.poll_health", return_value=True),
            patch(
                "urllib.request.urlopen",
                side_effect=lambda url, timeout: (_ for _ in ()).throw(
                    urllib.error.HTTPError(url, 404, "missing", {}, None)
                ),
            ),
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        verification = row.result_data["verification"]
        assert verification["state"] == "failed"
        assert "designed screen" in verification["message"]
        assert "/ports" in verification["message"]
        assert verification["screen_paths"] == ["/ports"]


def test_verify_build_healthy_when_designed_screen_responds(celery_app):
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _screen_build(celery_app)

    class _Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with celery_app.app_context():
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(SPEC, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run"),
            patch("app.services.runner.poll_health", return_value=True),
            patch("urllib.request.urlopen", return_value=_Response()),
        ):
            assert verify_build.run(idea_id, target_id) == "healthy"
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        assert row.result_data["verification"]["screen_paths"] == ["/ports"]


def test_verify_build_fails_when_screen_design_has_no_route(celery_app):
    """BUG.178: a 404 root must not count as a healthy designed screen."""
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        db.session.add(
            SecondaryActionResult(
                idea_id=idea_id,
                action_type="DESIGN_DOC",
                model_used="test",
                provider_used="ollama",
                result_data={
                    "screen_specs": [{"name": "Ports", "purpose": "List ports"}]
                },
                is_current=True,
                version=1,
            )
        )
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        row.result_data = {
            **row.result_data,
            "files": [
                {
                    "path": "src/app.py",
                    "content": (
                        "from flask import Flask, jsonify\n"
                        "app = Flask(__name__)\n"
                        "@app.route('/api/ports')\n"
                        "def ports():\n"
                        "    return jsonify([])\n"
                    ),
                }
            ],
        }
        db.session.commit()
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(SPEC, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run"),
            patch("app.services.runner.poll_health", return_value=True),
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
        stored = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        verification = stored.result_data["verification"]
        assert "no reachable screen route" in verification["message"]
        assert verification["screen_paths"] == []


def test_verify_build_fails_with_manual_step_when_frontend_not_built(celery_app):
    """REQ.146: an unbuilt Vite app gets the exact build instruction."""
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        spec = {**SPEC, "workdir": "/tmp/opencode/no-frontend-app"}
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(spec, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run") as start,
        ):
            with (
                patch(
                    "app.services.build_boot_checks.frontend_source_dir",
                    return_value=("/tmp/opencode/no-frontend-app/frontend", "frontend"),
                ),
                patch(
                    "app.services.build_boot_checks.frontend_bundle_ready",
                    return_value=False,
                ),
                patch("app.services.build_boot_checks.shutil.which", return_value=None),
            ):
                assert verify_build.run(idea_id, target_id) == "failed"
        assert not start.called
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        assert (
            "npm install && npm run build" in row.result_data["verification"]["message"]
        )


def test_verify_build_reports_port_conflict_plainly(celery_app):
    """REQ.146: a stray process on the app port is not a health-check failure."""
    from app.models import ManagedApp
    from app.tasks.supervision_tasks import verify_build

    idea_id, target_id = _written_build(celery_app)
    with celery_app.app_context():
        from app.models import Idea, InstanceBuildTarget

        idea = db.session.get(Idea, idea_id)
        target = db.session.get(InstanceBuildTarget, target_id)
        db.session.add(
            ManagedApp(
                instance_id=idea.instance_id,
                idea_id=idea.id,
                target_id=target.id,
                port=9999,
                state="failed",
                last_error="Address already in use",
            )
        )
        db.session.commit()
        spec = {**SPEC, "health_url": "http://127.0.0.1:9999/"}
        with (
            patch(
                "app.services.instance_helpers._spec_from_build_version",
                return_value=(spec, "run app", None),
            ),
            patch("app.tasks.supervision_tasks.start_managed_app.run"),
            patch("app.tasks.supervision_tasks._port_answering", return_value=True),
            patch("app.services.runner.poll_health", return_value=False),
        ):
            assert verify_build.run(idea_id, target_id) == "failed"
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE"
        ).one()
        assert (
            "already in use by another process"
            in row.result_data["verification"]["message"]
        )
