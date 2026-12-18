"""Full pipeline must continue through Design to a Build preview."""

import json
import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.extensions import db
from app.models import (
    IdeaStatus,
    InstanceBuildTarget,
    PromptRun,
    PromptRunStatus,
    SecondaryActionResult,
)
from tests.integration.test_build import MANIFEST, make_instance, seed_idea, seed_target

PRD = {
    "executive_summary": "Problem X for audience Y with KPI Z clearly stated here.",
    "user_personas": "Primary persona works this way and feels that pain daily.",
    "product_scope": "MVP must-haves listed, nice-to-haves deferred to phase two.",
    "functional_requirements": "Given a user When they act Then the system responds.",
    "non_functional_requirements": "99.9% uptime, encrypted data, GDPR posture.",
    "ux_guidelines": "Three-step flow with loading, empty and error states covered.",
    "assumptions_risks": "Depends on API Q with fallback and mitigation plan.",
    "open_questions": [],
}

DESIGN = {
    "architecture": "Single Flask service with SQLite and a small web client.",
    "screens": "Home list and idea detail with clear empty states.",
    "data_model": "Idea with id, title and status fields.",
    "api_contracts": "GET /api/ideas returns a list of ideas.",
    "build_notes": "Build the list first, then the detail screen.",
    "open_questions": [],
}


def test_full_pipeline_reaches_build_preview(celery_app, tmp_path):
    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(91, "FP")
        idea = seed_idea(db, inst.id, email="fp@t.test", status="SPARK")
        # no pre-registered repo: full pipeline must resolve one itself

        responses = [PRD, DESIGN, MANIFEST]
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            client = MagicMock()
            mock_cls.return_value = client
            client.generate_sync.side_effect = [
                {"response": json.dumps(payload)} for payload in responses
            ]
            from app.tasks.ollama_tasks import run_full_pipeline

            run_full_pipeline.run(str(idea.id))

        types = {
            row.action_type
            for row in SecondaryActionResult.query.filter_by(idea_id=idea.id).all()
        }
        assert "PRD_DOC" in types
        assert "DESIGN_DOC" in types
        assert "BUILD_CODE" in types, "pipeline stopped before the Build preview"
        assert InstanceBuildTarget.query.filter_by(instance_id=inst.id).count() == 1


def _tracking_run(celery_app, inst, email):
    idea = seed_idea(db, inst.id, email=email, status="SPARK")
    run = PromptRun(
        idea_id=idea.id,
        action_type="FULL_PIPELINE",
        status=PromptRunStatus.PENDING,
    )
    db.session.add(run)
    db.session.commit()
    return str(idea.id), str(run.id)


def test_full_run_fails_when_a_step_stores_no_result(celery_app):
    """A silent child must not leave a SUCCESS run with no artefacts."""
    with celery_app.app_context():
        inst = make_instance(92, "FPF")
        idea_id, run_id = _tracking_run(celery_app, inst, "fpf@t.test")
    from app.tasks.ollama_tasks import run_full_pipeline

    with celery_app.app_context():
        with (
            patch("app.tasks.ollama_tasks.run_secondary_action"),
            patch.object(run_full_pipeline, "max_retries", 0),
            pytest.raises(Exception, match="PRD_DOC"),
        ):
            run_full_pipeline.run(idea_id, run_id=run_id)
    with celery_app.app_context():
        tracked = db.session.get(PromptRun, uuid.UUID(run_id))
        assert tracked.status == PromptRunStatus.FAILED
        assert "PRD_DOC" in tracked.error


def test_full_pipeline_commits_build_target_before_the_child(celery_app):
    """The Build child runs in a fresh session and must see the new repo."""
    from unittest.mock import patch

    from app.tasks.ollama_tasks import run_full_pipeline

    with celery_app.app_context():
        inst = make_instance(94, "FPC")
        idea = seed_idea(db, inst.id, email="fpc@t.test", status="MAP")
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
            status=PromptRunStatus.PENDING,
        )
        db.session.add(run)
        db.session.commit()
        idea_id = str(idea.id)

    seen = []

    def _child(idea_id, action_type, **kwargs):
        # A fresh session cannot see uncommitted rows. Removing the session
        # before the query mirrors the child task's own app context.
        db.session.remove()
        target_id = (kwargs.get("extra_context") or {}).get("target_id")
        seen.append(
            db.session.get(InstanceBuildTarget, uuid.UUID(str(target_id)))
            if target_id
            else None
        )

    with celery_app.app_context():
        with (
            patch("app.tasks.ollama_tasks.run_secondary_action", side_effect=_child),
            patch.object(run_full_pipeline, "max_retries", 0),
            pytest.raises(Exception),
        ):
            run_full_pipeline.run(idea_id, run_id=None)
    assert len(seen) == 1
    assert seen[0] is not None, "build target was not committed before the child ran"


def test_full_run_records_the_child_failure_reason(celery_app):
    """The reason for a Build abort reaches the parent tracking run."""
    from app.tasks.ollama_tasks import _PipelineStepFailed, run_full_pipeline

    with celery_app.app_context():
        inst = make_instance(93, "FPB")
        idea = seed_idea(db, inst.id, email="fpb@t.test", status="MAP")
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
            status=PromptRunStatus.PENDING,
        )
        db.session.add(run)
        db.session.commit()
        run_id = str(run.id)
        idea_id = str(idea.id)

    with celery_app.app_context():
        with (
            patch(
                "app.tasks.ollama_tasks.run_secondary_action",
                side_effect=_PipelineStepFailed("No build repo selected"),
            ),
            patch.object(run_full_pipeline, "max_retries", 0),
            pytest.raises(Exception, match="No build repo selected"),
        ):
            run_full_pipeline.run(idea_id, run_id=run_id)
    with celery_app.app_context():
        tracked = db.session.get(PromptRun, uuid.UUID(run_id))
        assert tracked.status == PromptRunStatus.FAILED
        assert "No build repo selected" in tracked.error


def test_soft_time_limit_marks_parent_run_failed(celery_app):
    """BUG.166: non-retryable timeouts must not leave the parent RUNNING.

    SoftTimeLimitExceeded is in dont_autoretry_for, so retry counters never
    advance. The parent must be marked FAILED with the real error instead of
    waiting 45 minutes for the orphan reconciler.
    """
    from celery.exceptions import SoftTimeLimitExceeded

    from app.tasks.ollama_tasks import run_full_pipeline

    with celery_app.app_context():
        inst = make_instance(95, "SoftLimit")
        idea_id, run_id = _tracking_run(celery_app, inst, "softlimit@t.test")

        with patch(
            "app.tasks.ollama_tasks.run_secondary_action",
            side_effect=SoftTimeLimitExceeded(),
        ):
            with pytest.raises(SoftTimeLimitExceeded):
                run_full_pipeline.run(idea_id, run_id=run_id)

        db.session.expire_all()
        run = db.session.get(PromptRun, uuid.UUID(run_id))
        assert run.status == PromptRunStatus.FAILED
        assert "SoftTimeLimitExceeded" in (run.error or "")
        assert run.error_category != "orphaned"
