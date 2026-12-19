"""Persistent pipeline status for the Flutter shell.

The shell's bottom status bar is only useful if a full pipeline has a
server-side row before its child actions run. These tests cover the tracking
row created by the API and the compact aggregate polled by the shell.
"""

import uuid
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import (
    Idea,
    IdeaStatus,
    PromptRun,
    PromptRunStatus,
    Release,
    SecondaryActionResult,
)


def _idea(code=None):
    idea = Idea(
        reference_code=code or f"IDEA-{uuid.uuid4().hex[:8].upper()}",
        prompt_title="Pipeline status idea",
        raw_content="A small idea used by status tests.",
        status=IdeaStatus.SPARK,
    )
    db.session.add(idea)
    db.session.commit()
    return idea


def test_run_full_creates_tracking_run(app, admin_client):
    with app.app_context():
        idea_id = str(_idea().id)

    job = MagicMock()
    job.id = "task-123"
    with patch(
        "app.tasks.ollama_tasks.run_full_pipeline.delay", return_value=job
    ) as delay:
        response = admin_client.post(f"/api/v1/ideas/{idea_id}/run-full")

    assert response.status_code == 202
    data = response.get_json()["data"]
    assert data["task_id"] == "task-123"

    with app.app_context():
        run = PromptRun.query.filter_by(
            action_type="FULL_PIPELINE", idea_id=uuid.UUID(idea_id)
        ).one()
        assert data["run_id"] == str(run.id)
        assert run.status == PromptRunStatus.PENDING
        assert run.job_id == "task-123"
        delay.assert_called_once_with(idea_id, run_id=str(run.id))


def test_pipeline_status_returns_only_active_runs(app, admin_client):
    with app.app_context():
        idea = _idea()
        active = PromptRun(
            idea_id=idea.id,
            action_type="FULL_PIPELINE",
            status=PromptRunStatus.RUNNING,
        )
        finished = PromptRun(
            idea_id=idea.id,
            action_type="FULL_PIPELINE",
            status=PromptRunStatus.SUCCESS,
        )
        parent = _idea("IDEA-PARENT")
        release = Release(
            parent_idea_id=parent.id,
            name="Release 1.1",
            pipeline_status="running",
            pipeline_phase="design",
            pipeline_state={
                "children": {
                    str(uuid.uuid4()): {"prd": "done", "design": "running"},
                    str(uuid.uuid4()): {"prd": "done", "design": "pending"},
                }
            },
        )
        done_release = Release(
            parent_idea_id=parent.id,
            name="Release 1.0",
            pipeline_status="done",
            pipeline_phase="done",
        )
        db.session.add_all([active, finished, release, done_release])
        db.session.commit()
        release_id = str(release.id)
        reference_code = idea.reference_code

    response = admin_client.get("/api/v1/pipeline/status")

    assert response.status_code == 200
    data = response.get_json()["data"]
    assert len(data["idea_runs"]) == 1
    idea_run = data["idea_runs"][0]
    assert idea_run["status"] == "RUNNING"
    assert idea_run["reference_code"] == reference_code

    assert [r["release_id"] for r in data["release_runs"]] == [release_id]
    release_run = data["release_runs"][0]
    assert release_run["name"] == "Release 1.1"
    assert release_run["phase"] == "design"
    assert release_run["total"] == 2
    assert release_run["counts"]["prd"] == 2


def test_pipeline_status_keeps_recent_completed_run(app, admin_client):
    from datetime import datetime, timedelta, timezone

    with app.app_context():
        idea = _idea()
        run = PromptRun(
            idea_id=idea.id,
            action_type="FULL_PIPELINE",
            status=PromptRunStatus.SUCCESS,
            finished_at=datetime.now(timezone.utc) - timedelta(seconds=5),
        )
        db.session.add(run)
        db.session.commit()
        reference_code = idea.reference_code

    response = admin_client.get("/api/v1/pipeline/status")
    data = response.get_json()["data"]
    assert [r["reference_code"] for r in data["idea_runs"]] == [reference_code]
    assert data["idea_runs"][0]["status"] == "SUCCESS"


def test_pipeline_status_reports_current_phase(app, admin_client):
    from app.models import SecondaryActionResult

    with app.app_context():
        idea = _idea()
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="DESIGN_DOC",
                model_used="llama3:8b",
                provider_used="ollama",
                result_data={"architecture": "x" * 30},
                is_current=True,
                version=1,
            )
        )
        db.session.add(
            PromptRun(
                idea_id=idea.id,
                action_type="FULL_PIPELINE",
                status=PromptRunStatus.RUNNING,
            )
        )
        db.session.commit()

    data = admin_client.get("/api/v1/pipeline/status").get_json()["data"]
    # Active runs name the step being attempted; with only a Design stored,
    # the pipeline still needs to run Brief.
    assert data["idea_runs"][0]["phase"] == "Brief"


def test_full_pipeline_creates_linked_child_runs(celery_app, tmp_path):
    from app.tasks.ollama_tasks import run_full_pipeline
    from tests.integration.test_build import make_instance

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(96, "PSChild")
        idea = _idea()
        idea.instance_id = inst.id
        run = PromptRun(
            idea_id=idea.id,
            action_type="FULL_PIPELINE",
            status=PromptRunStatus.PENDING,
        )
        db.session.add(run)
        db.session.commit()
        idea_id, run_id = str(idea.id), str(run.id)

    def _store_result(idea_id, action_type, **kwargs):
        db.session.add(
            SecondaryActionResult(
                idea_id=uuid.UUID(str(idea_id)),
                action_type=action_type,
                model_used="test",
                provider_used="ollama",
                result_data={"summary": "ok"},
                is_current=True,
                version=1,
            )
        )
        child_run_id = kwargs.get("run_id")
        if child_run_id:
            child = db.session.get(PromptRun, uuid.UUID(str(child_run_id)))
            if child is not None:
                child.mark_success()
        db.session.commit()

    with celery_app.app_context():
        with patch(
            "app.tasks.ollama_tasks.run_secondary_action", side_effect=_store_result
        ):
            run_full_pipeline.run(idea_id, run_id=run_id)

    with celery_app.app_context():
        children = (
            PromptRun.query.filter_by(parent_run_id=uuid.UUID(run_id))
            .order_by(PromptRun.created_at.asc())
            .all()
        )
        assert [c.action_type for c in children] == [
            "PRD_DOC",
            "DESIGN_DOC",
            "BUILD_CODE",
        ]
        assert all(c.status == PromptRunStatus.SUCCESS for c in children)


def test_pipeline_status_reports_active_step_and_steps(app, admin_client):
    with app.app_context():
        idea = _idea()
        for atype in ("PRD_DOC", "DESIGN_DOC"):
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type=atype,
                    model_used="test",
                    provider_used="ollama",
                    result_data={"summary": "ok"},
                    is_current=True,
                    version=1,
                )
            )
        run = PromptRun(
            idea_id=idea.id,
            action_type="FULL_PIPELINE",
            status=PromptRunStatus.RUNNING,
            error="parent failed",
        )
        db.session.add(run)
        db.session.flush()
        child = PromptRun(
            idea_id=idea.id,
            parent_run_id=run.id,
            action_type="BUILD_CODE",
            status=PromptRunStatus.FAILED,
            error="No build repo matched this run's target",
        )
        db.session.add(child)
        db.session.commit()
        reference_code = idea.reference_code

    data = admin_client.get("/api/v1/pipeline/status").get_json()["data"]
    row = next(r for r in data["idea_runs"] if r["reference_code"] == reference_code)
    assert row["phase"] == "Build"
    assert row["error"] == "parent failed"
    assert row["steps"][0]["action_type"] == "BUILD_CODE"
    assert "No build repo matched" in row["steps"][0]["error"]


def test_full_pipeline_task_marks_its_tracking_run_complete(celery_app, tmp_path):
    from app.tasks.ollama_tasks import run_full_pipeline
    from tests.integration.test_build import make_instance

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(97, "PSDone")
        idea = _idea()
        idea.instance_id = inst.id
        run = PromptRun(
            idea_id=idea.id,
            action_type="FULL_PIPELINE",
            status=PromptRunStatus.PENDING,
        )
        db.session.add(run)
        db.session.commit()
        idea_id = str(idea.id)
        run_id = str(run.id)

    def _store_result(idea_id, action_type, **kwargs):
        db.session.add(
            SecondaryActionResult(
                idea_id=uuid.UUID(str(idea_id)),
                action_type=action_type,
                model_used="test",
                provider_used="ollama",
                result_data={"summary": "ok"},
                is_current=True,
                version=1,
            )
        )
        db.session.commit()

    with celery_app.app_context():
        with patch(
            "app.tasks.ollama_tasks.run_secondary_action", side_effect=_store_result
        ) as secondary:
            run_full_pipeline.run(idea_id, run_id=run_id)
        assert secondary.called
    with celery_app.app_context():
        tracked = db.session.get(PromptRun, uuid.UUID(run_id))
        assert tracked.status == PromptRunStatus.SUCCESS
        assert tracked.finished_at is not None
