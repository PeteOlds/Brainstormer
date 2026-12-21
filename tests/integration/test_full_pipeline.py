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
    "screens": "API only — no UI/screens; external clients consume the JSON API.",
    "data_model": "Idea with id, title and status fields.",
    "api_contracts": "GET /api/ideas returns a list of ideas.",
    "build_notes": "Build the list endpoint first, then the detail endpoint.",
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


def test_full_pipeline_commits_build_target_before_the_child(celery_app, tmp_path):
    """The Build child runs in a fresh session and must see the new repo."""
    from unittest.mock import patch

    from app.tasks.ollama_tasks import run_full_pipeline

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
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
    """REQ.144 (was BUG.166): timeouts must fail the parent immediately
    with readable wording — never a raw exception name, never RUNNING
    until the orphan reconciler mislabels it 45 minutes later.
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
            with pytest.raises(Exception, match="timed out"):
                run_full_pipeline.run(idea_id, run_id=run_id)

        db.session.expire_all()
        run = db.session.get(PromptRun, uuid.UUID(run_id))
        assert run.status == PromptRunStatus.FAILED
        assert "PRD_DOC: timed out after" in (run.error or "")
        assert "SoftTimeLimitExceeded" not in (run.error or "")
        assert run.error_category == "timeout"
        children = PromptRun.query.filter_by(parent_run_id=run.id).all()
        assert len(children) == 1
        assert children[0].status == PromptRunStatus.FAILED
        assert children[0].error_category == "timeout"


def test_step_failure_copies_child_reason_and_category(celery_app):
    """REQ.144: the parent reports '<STEP>: <child reason>' with the
    child's error category, and the chain stops (no later steps run)."""
    from app.tasks.ollama_tasks import run_full_pipeline

    with celery_app.app_context():
        inst = make_instance(96, "FPReason")
        idea = seed_idea(db, inst.id, email="fpreason@t.test", status="MAP")
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="PRD_DOC",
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
        idea_id, run_id = str(idea.id), str(run.id)

    def _fail_child(idea_id, action_type, **kwargs):
        child = db.session.get(PromptRun, uuid.UUID(str(kwargs["run_id"])))
        child.mark_failed("Ollama unreachable at http://x: connection refused")
        db.session.commit()

    with celery_app.app_context():
        with (
            patch(
                "app.tasks.ollama_tasks.run_secondary_action", side_effect=_fail_child
            ),
            pytest.raises(Exception, match="DESIGN_DOC"),
        ):
            run_full_pipeline.run(idea_id, run_id=run_id)
    with celery_app.app_context():
        tracked = db.session.get(PromptRun, uuid.UUID(run_id))
        assert tracked.status == PromptRunStatus.FAILED
        assert tracked.error == (
            "DESIGN_DOC: Ollama unreachable at http://x: connection refused"
        )
        assert tracked.error_category == "provider_unavailable"
        children = PromptRun.query.filter_by(parent_run_id=tracked.id).all()
        assert [c.action_type for c in children] == ["DESIGN_DOC"]


def test_pipeline_steps_use_resolved_role_queues(celery_app, tmp_path):
    """REQ.144: Build steps enqueue on the code role's queue; Brief and
    Design stay on the fast ollama lane. OpenCode keeps its own queue."""
    from app.models import ModelRoleConfig
    from app.tasks.ollama_tasks import run_full_pipeline, run_pipeline_step

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(97, "FPQueue")
        idea = seed_idea(db, inst.id, email="fpqueue@t.test", status="MAP")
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
        db.session.add(
            ModelRoleConfig(
                instance_id=inst.id,
                role="code",
                provider="ollama",
                model_name="coder:3b",
            )
        )
        run = PromptRun(
            idea_id=idea.id,
            action_type="FULL_PIPELINE",
            status=PromptRunStatus.PENDING,
        )
        db.session.add(run)
        db.session.commit()
        idea_id, run_id = str(idea.id), str(run.id)
        inst_id = inst.id

    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.enqueue_generation") as enqueue:
            run_full_pipeline.run(idea_id, run_id=run_id)
        enqueue.assert_called_once()
        args, kwargs = enqueue.call_args
        assert args[0] is run_pipeline_step
        assert args[1] == [idea_id, "BUILD_CODE"]
        assert kwargs["queue"] == "code"

    with celery_app.app_context():
        # A fresh idea with no artefacts starts at Brief on the fast lane.
        fresh = seed_idea(db, inst_id, email="fpqueue2@t.test", status="SPARK")
        fresh_id = str(fresh.id)
        with patch("app.tasks.ollama_tasks.enqueue_generation") as enqueue:
            run_full_pipeline.run(fresh_id)
        assert enqueue.call_args.args[1] == [fresh_id, "PRD_DOC"]
        assert enqueue.call_args.kwargs["queue"] == "ollama"

        # OpenCode keeps its dedicated serial queue for the code role.
        role = ModelRoleConfig.query.filter_by(instance_id=inst_id, role="code").one()
        role.provider = "opencode"
        db.session.commit()
        with patch("app.tasks.ollama_tasks.enqueue_generation") as enqueue:
            run_full_pipeline.run(idea_id, run_id=run_id)
        assert enqueue.call_args.kwargs["queue"] == "opencode"


def test_parent_keeps_original_start_time_across_steps(celery_app, tmp_path):
    """REQ.144: re-entering RUNNING must not reset started_at; duration
    is wall-clock across the whole chain."""
    from datetime import datetime, timedelta, timezone

    from app.tasks.ollama_tasks import run_full_pipeline

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(98, "FPStart")
        idea = seed_idea(db, inst.id, email="fpstart@t.test", status="SPARK")
        original_start = datetime.now(timezone.utc) - timedelta(minutes=10)
        run = PromptRun(
            idea_id=idea.id,
            action_type="FULL_PIPELINE",
            status=PromptRunStatus.PENDING,
            started_at=original_start,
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
        child_id = kwargs.get("run_id")
        if child_id:
            child = db.session.get(PromptRun, uuid.UUID(str(child_id)))
            if child is not None:
                child.mark_success()
        db.session.commit()

    with celery_app.app_context():
        with patch(
            "app.tasks.ollama_tasks.run_secondary_action", side_effect=_store_result
        ):
            run_full_pipeline.run(idea_id, run_id=run_id)
    with celery_app.app_context():
        tracked = db.session.get(PromptRun, uuid.UUID(run_id))
        assert tracked.status == PromptRunStatus.SUCCESS
        from app.models.types import ensure_aware

        assert ensure_aware(tracked.started_at) == original_start
        assert tracked.duration_seconds >= 600


def test_full_pipeline_no_op_reports_skipped(celery_app):
    """REQ.145: SUCCESS with no work must say which artefacts were reused."""
    from app.tasks.ollama_tasks import run_full_pipeline

    with celery_app.app_context():
        inst = make_instance(199, "FPSkip")
        idea = seed_idea(db, inst.id, email="fpskip@t.test", status="SHIP")
        for atype in ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE"):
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
        idea_id, run_id = str(idea.id), str(run.id)

    with celery_app.app_context():
        run_full_pipeline.run(idea_id, run_id=run_id)

    with celery_app.app_context():
        tracked = db.session.get(PromptRun, uuid.UUID(run_id))
        assert tracked.status == PromptRunStatus.SUCCESS
        assert tracked.error_category == "skipped"
        assert "PRD_DOC" in tracked.error
        assert "nothing was regenerated" in tracked.error


def test_failed_build_step_restores_pre_build_status(celery_app, tmp_path):
    """BUG.176: a rejected Build preview must not strand the idea in SHIP."""
    from app.models import IdeaStatusHistory, User
    from app.tasks.ollama_tasks import run_full_pipeline

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(198, "FPFail")
        idea = seed_idea(db, inst.id, email="fpfail@t.test", status="MAP")
        idea.created_by_id = User.query.filter_by(email="fpfail@t.test").one().id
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
        idea_id, run_id = str(idea.id), str(run.id)

    with celery_app.app_context():
        with (
            patch(
                "app.tasks.ollama_tasks.run_secondary_action",
                side_effect=RuntimeError("preview rejected"),
            ),
            pytest.raises(Exception, match="BUILD_CODE"),
        ):
            run_full_pipeline.run(idea_id, run_id=run_id)

    with celery_app.app_context():
        stored = db.session.get(type(idea), uuid.UUID(idea_id))
        assert stored.status == IdeaStatus.MAP
        tracked = db.session.get(PromptRun, uuid.UUID(run_id))
        assert tracked.status == PromptRunStatus.FAILED
        assert "BUILD_CODE" in tracked.error
        history = IdeaStatusHistory.query.filter_by(idea_id=stored.id).all()
        assert any(
            h.old_status == IdeaStatus.SHIP and h.new_status == IdeaStatus.MAP
            for h in history
        )


def test_failed_build_from_ship_with_no_build_returns_to_map(celery_app, tmp_path):
    """BUG.179: SHIP without a written build is not a valid resting state."""
    from app.tasks.ollama_tasks import run_full_pipeline

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(197, "FPShip")
        idea = seed_idea(db, inst.id, email="fpship@t.test", status="SHIP")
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
        idea_id, run_id = str(idea.id), str(run.id)

    with celery_app.app_context():
        with (
            patch(
                "app.tasks.ollama_tasks.run_secondary_action",
                side_effect=RuntimeError("preview rejected"),
            ),
            pytest.raises(Exception, match="BUILD_CODE"),
        ):
            run_full_pipeline.run(idea_id, run_id=run_id)

    with celery_app.app_context():
        import uuid as _uuid

        stored = db.session.get(type(idea), _uuid.UUID(idea_id))
        assert stored.status == IdeaStatus.MAP
        tracked = db.session.get(PromptRun, _uuid.UUID(run_id))
        assert tracked.status == PromptRunStatus.FAILED
