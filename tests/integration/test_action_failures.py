"""BUG.191: plain-language failure reasons on the Idea detail path."""

from datetime import datetime, timezone

from app.extensions import db
from app.models import Idea, PromptRun, PromptRunStatus, SecondaryActionResult
from app.services.action_errors import action_failures_for_idea, friendly_action_error


def test_friendly_action_error_strips_noise():
    assert "too long" in friendly_action_error(
        "billiard.exceptions.SoftTimeLimitExceeded: SoftTimeLimitExceeded()"
    )
    assert "interrupted" in friendly_action_error(
        "RuntimeError: Orphaned: no live job (worker restarted or queue purged)"
    )
    err = friendly_action_error(
        "ProviderError: Model 'opencode/x' is not available on the OpenCode server (available: opencode/y). Choose another model."
    )
    assert err.startswith("Model 'opencode/x' is not available")
    assert "ProviderError" not in err
    assert "Could not reach" in friendly_action_error(
        "httpx.ConnectError: Connection refused"
    )
    assert friendly_action_error(None).startswith("This step stopped")


def test_friendly_action_error_drops_traceback():
    raw = (
        "Traceback (most recent call last):\n"
        '  File "/app/app/tasks/ollama_tasks.py", line 10, in run\n'
        "ValueError: Build preview rejected: missing contracted routes: GET /api/import\n"
    )
    assert friendly_action_error(raw).startswith("ValueError: Build preview rejected")


def test_action_failures_latest_per_type(app):
    with app.app_context():
        idea = Idea(
            instance_id=None,
            reference_code="IDEA-FAIL-1",
            prompt_title="Failure test",
            raw_content="Build me an app",
        )
        db.session.add(idea)
        db.session.commit()
        now = datetime.now(timezone.utc)
        for action_type, err, mins in [
            ("BUILD_CODE", "SoftTimeLimitExceeded", 10),
            ("BUILD_CODE", "Model unavailable: opencode/nope", 1),
            ("PRD_DOC", "Orphaned: no live job", 5),
        ]:
            finished = datetime.fromtimestamp(
                now.timestamp() - mins * 60, timezone.utc
            ).replace(tzinfo=None)
            db.session.add(
                PromptRun(
                    idea_id=idea.id,
                    action_type=action_type,
                    status=PromptRunStatus.FAILED,
                    triggered_by="manual",
                    job_type="ai",
                    error=err,
                    finished_at=finished,
                )
            )
        db.session.commit()
        failures = {
            f["action_type"]: f["error"] for f in action_failures_for_idea(idea)
        }
    assert set(failures) == {"BUILD_CODE", "PRD_DOC"}
    assert "Model unavailable" in failures["BUILD_CODE"]
    assert "interrupted" in failures["PRD_DOC"]


def test_detail_and_run_status_expose_friendly_errors(app, auth_headers):
    with app.app_context():
        idea = Idea(
            instance_id=None,
            reference_code="IDEA-FAIL-2",
            prompt_title="Failure API",
            raw_content="Build me an app",
        )
        db.session.add(idea)
        db.session.commit()
        run = PromptRun(
            idea_id=idea.id,
            action_type="DESIGN_DOC",
            status=PromptRunStatus.FAILED,
            triggered_by="manual",
            job_type="ai",
            error="SoftTimeLimitExceeded: SoftTimeLimitExceeded()",
        )
        db.session.add(run)
        db.session.commit()
        idea_id, run_id = str(idea.id), str(run.id)

    client = app.test_client()
    detail = client.get(f"/api/v1/ideas/{idea_id}", headers=auth_headers)
    assert detail.status_code == 200
    failures = detail.get_json()["data"]["action_failures"]
    assert len(failures) == 1
    assert failures[0]["action_type"] == "DESIGN_DOC"
    assert "too long" in failures[0]["error"]

    status = client.get(
        f"/api/v1/ideas/{idea_id}/actions/{run_id}/status", headers=auth_headers
    )
    assert status.status_code == 200
    assert "too long" in status.get_json()["data"]["error"]


def test_failure_reports_current_artefact_context(app):
    """IDEA-5799: a resolved failure is hidden; an interrupted rebuild after
    a healthy written build is reported with current-artefact context."""
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    with app.app_context():
        idea = Idea(
            instance_id=None,
            reference_code="IDEA-5799",
            prompt_title="CVS Importer",
            raw_content="Build importer",
        )
        db.session.add(idea)
        db.session.flush()
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="qwen2.5-coder:7b-instruct",
                provider_used="ollama",
                version=3,
                is_current=True,
                executed_at=now - timedelta(days=10),
                result_data={"written": True, "verification": {"state": "healthy"}},
            )
        )
        db.session.add(
            PromptRun(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                status=PromptRunStatus.FAILED,
                triggered_by="manual",
                job_type="ai",
                error="Orphaned: no live job (worker restarted or queue purged)",
                finished_at=now - timedelta(days=3),
            )
        )
        db.session.commit()
        failures = action_failures_for_idea(idea)
        assert len(failures) == 1
        assert failures[0]["has_current_result"] is True
        assert failures[0]["current_version"] == 3
        assert failures[0]["current_verified"] is True

        # A later successful run resolves the failure completely.
        db.session.add(
            PromptRun(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                status=PromptRunStatus.SUCCESS,
                triggered_by="manual",
                job_type="ai",
                finished_at=now - timedelta(hours=1),
            )
        )
        db.session.commit()
        assert action_failures_for_idea(idea) == []
