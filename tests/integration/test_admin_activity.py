"""REQ.137: full-pipeline child runs are exposed in Activity."""

import uuid

from app.extensions import db
from app.models import PromptRun, PromptRunStatus, UserRole
from tests.integration.test_build import grant, login, make_instance, make_user


def test_activity_full_pipeline_includes_scoped_phases(app, client):
    with app.app_context():
        inst = make_instance(274, "Activity phases")
        admin = make_user("activity-phases@t.test")
        admin.role = UserRole.ADMIN
        grant(admin, inst, "INSTANCE_ADMIN")
        parent = PromptRun(
            instance_id=inst.id,
            action_type="FULL_PIPELINE",
            triggered_by="manual",
            status=PromptRunStatus.FAILED,
            job_type="ai",
            duration_seconds=30.0,
        )
        db.session.add(parent)
        db.session.flush()
        for action, duration, provider, model in (
            ("PRD_DOC", 12.5, "ollama", "gemma3:latest"),
            ("DESIGN_DOC", 17.5, "openai", "gpt-4o"),
        ):
            db.session.add(
                PromptRun(
                    instance_id=inst.id,
                    parent_run_id=parent.id,
                    action_type=action,
                    triggered_by="full_pipeline",
                    status=PromptRunStatus.SUCCESS,
                    job_type="ai",
                    provider=provider,
                    model=model,
                    duration_seconds=duration,
                )
            )
        # A child from another instance must never leak into this stream.
        other = make_instance(275, "Other activity")
        db.session.add(
            PromptRun(
                instance_id=other.id,
                parent_run_id=parent.id,
                action_type="BUILD_CODE",
                triggered_by="full_pipeline",
                status=PromptRunStatus.SUCCESS,
                job_type="ai",
            )
        )
        db.session.commit()
        headers = login(client, "activity-phases@t.test", inst.id)
        parent_id = str(parent.id)

    res = client.get("/api/v1/admin/activity/stats?days=30", headers=headers)
    assert res.status_code == 200, res.get_json()
    runs = res.get_json()["data"]["recent_runs"]
    parent_row = next(r for r in runs if r["id"] == parent_id)
    phases = parent_row["phases"]
    assert [p["action_type"] for p in phases] == ["PRD_DOC", "DESIGN_DOC"]
    assert phases[0]["provider"] == "ollama"
    assert phases[0]["model"] == "gemma3:latest"
    assert phases[0]["duration_seconds"] == 12.5
    assert phases[1]["provider"] == "openai"
    assert all(p["status"] == "SUCCESS" for p in phases)


def test_activity_non_pipeline_runs_have_no_phases(app, client):
    with app.app_context():
        inst = make_instance(276, "Plain activity")
        admin = make_user("activity-plain@t.test")
        admin.role = UserRole.ADMIN
        grant(admin, inst, "INSTANCE_ADMIN")
        db.session.add(
            PromptRun(
                instance_id=inst.id,
                action_type="REFINE",
                triggered_by="manual",
                status=PromptRunStatus.SUCCESS,
                job_type="ai",
            )
        )
        db.session.commit()
        headers = login(client, "activity-plain@t.test", inst.id)

    res = client.get("/api/v1/admin/activity/stats?days=30", headers=headers)
    runs = res.get_json()["data"]["recent_runs"]
    assert runs
    assert all("phases" not in r for r in runs)
