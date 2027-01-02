"""R7: no false stalls or false failures in the agentic gates."""

from datetime import datetime, timedelta, timezone

import pytest

from app.extensions import db
from app.models import (
    Comment,
    Idea,
    Instance,
    PromptRun,
    PromptRunStatus,
    SecondaryActionResult,
    User,
    UserRole,
)
from app.models.idea_test import IdeaTest, TestRun, TestRunStatus, TestStatus
from app.services.build_audit import audit_context_for_preview
from app.services.build_manifest_checks import BuildManifestError
from app.services.release_pipeline import _proof_state
from app.tasks import ollama_tasks


def _now():
    return datetime.now(timezone.utc)


def test_orphan_reconciler_threshold_exceeds_opencode_ceiling(app):
    """BUG.193: a 50-minute OpenCode run is not killed; a 70-minute orphan is."""
    with app.app_context():
        assert app.config["OPENCODE_TIME_LIMIT"] >= 2820
        recent = PromptRun(
            idea_id=None,
            action_type="BUILD_CODE",
            status=PromptRunStatus.RUNNING,
            triggered_by="manual",
            job_type="ai",
            provider="opencode",
            queue="opencode",
            created_at=_now() - timedelta(minutes=50),
        )
        ancient = PromptRun(
            idea_id=None,
            action_type="BUILD_CODE",
            status=PromptRunStatus.RUNNING,
            triggered_by="manual",
            job_type="ai",
            provider="opencode",
            queue="opencode",
            created_at=_now() - timedelta(minutes=70),
        )
        db.session.add_all([recent, ancient])
        db.session.commit()
        ollama_tasks.check_due_prompts()
        db.session.refresh(recent)
        db.session.refresh(ancient)
        assert recent.status == PromptRunStatus.RUNNING
        assert ancient.status == PromptRunStatus.FAILED


def test_fast_queue_orphan_reconciles_within_twenty_minutes(app):
    """BUG.200: ollama/code orphans must not wait the 60-min OpenCode ceiling."""
    with app.app_context():
        recent = PromptRun(
            idea_id=None,
            action_type="BUILD_REVIEW",
            status=PromptRunStatus.RUNNING,
            triggered_by="manual",
            job_type="ai",
            provider="ollama",
            queue="ollama",
            created_at=_now() - timedelta(minutes=10),
        )
        stale = PromptRun(
            idea_id=None,
            action_type="BUILD_REVIEW",
            status=PromptRunStatus.RUNNING,
            triggered_by="manual",
            job_type="ai",
            provider="ollama",
            queue="ollama",
            created_at=_now() - timedelta(minutes=25),
        )
        db.session.add_all([recent, stale])
        db.session.commit()
        ollama_tasks.check_due_prompts()
        db.session.refresh(recent)
        db.session.refresh(stale)
        assert recent.status == PromptRunStatus.RUNNING
        assert stale.status == PromptRunStatus.FAILED
        assert "Orphaned" in (stale.error or "")


def test_proof_scopes_auto_verify_and_ignores_stale_checks(app, tmp_path):
    """BUG.194: second written build gets its own proof without stale failures."""
    from tests.unit.test_release_proof_gate import _seed

    with app.app_context():
        inst, _p, child, _r, target, build_v1, _state = _seed(app, tmp_path)
        # Version 1 proof: matching version-scoped auto-verify run.
        run_v1 = TestRun(
            idea_id=child.id,
            status=TestRunStatus.COMPLETED,
            started_at=_now(),
            finished_at=_now(),
            triggered_by="auto-verify",
            build_version_id=build_v1.id,
        )
        db.session.add(run_v1)
        db.session.add(
            IdeaTest(
                idea_id=child.id,
                instance_id=inst.id,
                name="smoke",
                status=TestStatus.PASSED,
                source="build",
                last_run_at=_now(),
            )
        )
        db.session.commit()
        assert _proof_state(child, build_v1)[0] == "passed"

        # Second written version of the same idea.
        build_v2 = SecondaryActionResult(
            idea_id=child.id,
            action_type="BUILD_CODE",
            model_used="m",
            provider_used="ollama",
            result_data={
                "summary": "v2",
                "files": [{"path": "app.py", "content": "print(2)"}],
                "written": True,
                "verification": {"state": "healthy", "message": "App booted."},
            },
            version=2,
            is_current=True,
            target_id=str(target.id),
            target_name=target.name,
            instance_id=inst.id,
        )
        db.session.add(build_v2)
        db.session.commit()
        # Stale FAILED check from v1 must not block v2 proof.
        db.session.add(
            IdeaTest(
                idea_id=child.id,
                instance_id=inst.id,
                name="old failed check",
                status=TestStatus.FAILED,
                source="build",
                last_run_at=_now() - timedelta(minutes=10),
            )
        )
        db.session.add(
            TestRun(
                idea_id=child.id,
                status=TestRunStatus.COMPLETED,
                started_at=_now(),
                finished_at=_now(),
                triggered_by="auto-verify",
                build_version_id=build_v2.id,
            )
        )
        db.session.commit()
        assert _proof_state(child, build_v2)[0] == "passed"

        # No matching auto-verify run on a third version -> bounded timeout.
        build_v3 = SecondaryActionResult(
            idea_id=child.id,
            action_type="BUILD_CODE",
            model_used="m",
            provider_used="ollama",
            result_data={
                "summary": "v3",
                "files": [{"path": "app.py", "content": "print(3)"}],
                "written": True,
                "verification": {"state": "healthy", "message": "App booted."},
                "auto_tests_queued": False,
            },
            version=3,
            is_current=False,
            target_id=str(target.id),
            target_name=target.name,
            instance_id=inst.id,
        )
        db.session.add(build_v3)
        db.session.commit()
        build_v3.executed_at = _now() - timedelta(hours=2)
        db.session.commit()
        status, reason, _evidence = _proof_state(child, build_v3)
        assert status == "failed"
        assert "Proof timed out" in reason


def test_audit_context_excludes_scaffold_and_keeps_requirements(app, tmp_path):
    """REQ.156: server-authored scaffold must not crowd out requirements/tests."""
    from app.services.build_opencode_config import SCAFFOLD_FILES

    with app.app_context():
        inst = Instance(number=992, name="Audit ctx")
        db.session.add(inst)
        db.session.flush()
        idea = Idea(
            instance_id=inst.id,
            reference_code="IDEA-9920",
            prompt_title="Audit context",
            raw_content="Fix it",
        )
        db.session.add(idea)
        db.session.flush()
        user = User(email="audit-ctx@test.local", role=UserRole.USER)
        user.set_password("password123")
        db.session.add(user)
        db.session.flush()
        db.session.add(
            Comment(
                idea_id=idea.id,
                user_id=user.id,
                body="Keep the CSV import button visible",
                scope="idea",
                is_ignored=False,
                is_deleted=False,
            )
        )
        db.session.commit()
        files = [
            {"path": path, "content": "x" * 3000}
            for path in ["AGENTS.md", *SCAFFOLD_FILES.keys()]
        ] + [
            {"path": "app.py", "content": "print('hello')\n" * 200},
        ]
        context = audit_context_for_preview(
            idea,
            {"files": files, "tests": [{"name": "GET /api/table returns rows"}]},
            str(tmp_path),
        )
        assert "AGENTS.md" not in context
        assert "Keep the CSV import button visible" in context
        assert "GET /api/table returns rows" in context


def test_scaffold_cap_rejects_oversized_model_preview(app):
    """BUG.195: 21 app files + 5 scaffold files cannot be stored as a preview."""
    from app.schemas.ollama_schemas import BUILD_MAX_FILES
    from app.services.build_opencode_config import SCAFFOLD_FILES
    from app.tasks.ollama_tasks import check_scaffold_file_cap

    with app.app_context():
        limit = BUILD_MAX_FILES - len(SCAFFOLD_FILES) - 1
        check_scaffold_file_cap(limit)
        with pytest.raises(BuildManifestError, match="too many app files"):
            check_scaffold_file_cap(limit + 1)
