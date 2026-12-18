"""BUG.115 measure-first: failure taxonomy + funnel collection."""

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "build_funnel_report",
    Path(__file__).resolve().parents[2] / "scripts" / "build_funnel_report.py",
)
funnel = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(funnel)


def test_failure_category_buckets():
    assert (
        funnel.failure_category("ProviderError: OpenCode run failed")
        == "provider/opencode env"
    )
    assert funnel.failure_category("ReadTimeout: timed out") == "timeout"
    assert (
        funnel.failure_category("x contains a TODO/FIXME/placeholder marker")
        == "lint: placeholder"
    )
    assert (
        funnel.failure_category("ValidationError: 1 validation error") == "validation"
    )
    assert (
        funnel.failure_category("This build has no runnable entry point")
        == "no runnable entrypoint"
    )
    assert (
        funnel.failure_category("No pending preview for this target")
        == "confirm without preview"
    )
    assert (
        funnel.failure_category("Write failed: [Errno 13] Permission denied")
        == "write permission"
    )
    assert funnel.failure_category("") == "(no message)"


def test_collect_report_funnel_counts(app):
    from app.extensions import db
    from app.models import Idea, ManagedApp, PromptRun, SecondaryActionResult
    from tests.integration.test_build import make_instance, seed_idea

    with app.app_context():
        inst = make_instance(290, "Funnel")
        idea = seed_idea(db, inst.id, email="funnel@t.test")
        db.session.add_all(
            [
                PromptRun(
                    idea_id=idea.id,
                    prompt_config_id=None,
                    action_type="BUILD_CODE",
                    status="SUCCESS",
                    provider="ollama",
                    triggered_by="manual",
                ),
                PromptRun(
                    idea_id=idea.id,
                    prompt_config_id=None,
                    action_type="BUILD_CODE",
                    status="FAILED",
                    provider="ollama",
                    triggered_by="manual",
                    error="src/app.py contains a TODO/FIXME/placeholder marker",
                ),
                SecondaryActionResult(
                    idea_id=idea.id,
                    instance_id=inst.id,
                    action_type="BUILD_CODE",
                    model_used="llama3:8b",
                    result_data={
                        "written": True,
                        "files": [],
                        "verification": {"state": "healthy"},
                    },
                ),
                ManagedApp(instance_id=inst.id, idea_id=idea.id, state="failed"),
            ]
        )
        db.session.commit()

        report = funnel.collect_report()
        assert report["runs_total"] == 2
        assert report["runs_by_provider"]["ollama"] == {"success": 1, "total": 2}
        assert report["failure_categories"] == {"lint: placeholder": 1}
        assert report["written_total"] == 1
        assert report["written_with_verification"] == 1
        assert report["written_verification_by_state"] == {"healthy": 1}
        assert report["managed_apps_by_state"] == {"failed": 1}


def test_collect_report_breaks_down_by_model_role(app):
    """REQ.134: funnel report shows duration/success per model role."""
    from app.extensions import db
    from app.models import Idea, PromptRun
    from tests.integration.test_build import make_instance, seed_idea

    with app.app_context():
        inst = make_instance(291, "FunnelRoles")
        idea = seed_idea(db, inst.id, email="funnel-roles@t.test")
        db.session.add_all(
            [
                PromptRun(
                    idea_id=idea.id,
                    prompt_config_id=None,
                    action_type="BUILD_CODE",
                    status="SUCCESS",
                    provider="ollama",
                    model="qwen2.5-coder:14b",
                    triggered_by="manual",
                    duration_seconds=12.5,
                ),
                PromptRun(
                    idea_id=idea.id,
                    prompt_config_id=None,
                    action_type="REFINE",
                    status="SUCCESS",
                    provider="ollama",
                    model="gemma3:latest",
                    triggered_by="manual",
                    duration_seconds=4.5,
                ),
                PromptRun(
                    idea_id=idea.id,
                    prompt_config_id=None,
                    action_type="PRD_DOC",
                    status="FAILED",
                    provider="ollama",
                    model="gemma3:latest",
                    triggered_by="manual",
                    duration_seconds=2.0,
                ),
            ]
        )
        db.session.commit()
        report = funnel.collect_report()
        assert report["runs_by_role"]["code"] == {
            "total": 1,
            "success": 1,
            "failed": 0,
            "avg_seconds": 12.5,
        }
        assert report["runs_by_role"]["analysis"]["total"] == 2
        assert report["runs_by_role"]["analysis"]["success"] == 1
        assert report["runs_by_role"]["analysis"]["failed"] == 1
        assert report["runs_by_role"]["analysis"]["avg_seconds"] == 3.2
