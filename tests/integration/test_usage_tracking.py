"""AI usage and cost tracking: spend breakdown, windows, per idea/release."""

from app.extensions import db
from app.models import (
    ROLE_INSTANCE_ADMIN,
    AISpendLedger,
    Idea,
    IdeaStatus,
    PromptConfig,
    PromptRun,
    Release,
    UserRole,
)
from tests.integration.test_build import grant, login, make_instance, make_user


def _add_spend(
    instance_id,
    provider,
    model,
    prompt_tokens,
    completion_tokens,
    cost_cents,
    run_id=None,
):
    db.session.add(
        AISpendLedger(
            instance_id=instance_id,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_cents=cost_cents,
            run_id=run_id,
        )
    )
    db.session.commit()


def test_spend_breakdown_groups_by_provider_and_model(app):
    from app.services.llm_backends import spend_breakdown

    with app.app_context():
        inst = make_instance(291, "Usage")
        _add_spend(inst.id, "openai", "openai/gpt-4o-mini", 100, 50, 7)
        _add_spend(inst.id, "openai", "openai/gpt-4o", 200, 100, 14)
        _add_spend(inst.id, "ollama", "llama3:8b", 40, 20, 0)
        grouped = spend_breakdown(inst.id, days=30)

    assert grouped["window_days"] == 30
    assert grouped["prompt_tokens"] == 340
    assert grouped["completion_tokens"] == 170
    assert grouped["cost_cents"] == 21
    assert len(grouped["by_model"]) == 3
    assert "openai" in grouped["by_provider"]
    assert grouped["by_provider"]["openai"]["models"]["openai/gpt-4o-mini"] == {
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "cost_cents": 7,
    }


def test_spend_api_window_and_model_filter(app, client):
    with app.app_context():
        inst = make_instance(292, "Usage")
        admin = make_user("usage-spend@t.test")
        admin.role = UserRole.ADMIN
        grant(admin, inst, ROLE_INSTANCE_ADMIN)
        db.session.add(
            AISpendLedger(
                instance_id=inst.id,
                provider="openai",
                model="openai/gpt-4o-mini",
                prompt_tokens=100,
                completion_tokens=50,
                cost_cents=7,
            )
        )
        db.session.add(
            AISpendLedger(
                instance_id=inst.id,
                provider="openai",
                model="openai/gpt-4o",
                prompt_tokens=200,
                completion_tokens=100,
                cost_cents=14,
            )
        )
        db.session.commit()
        iid = str(inst.id)

    headers = login(client, "usage-spend@t.test", iid)
    res = client.get(
        f"/api/v1/instances/{iid}/spend?days=30&provider=openai&model=openai/gpt-4o-mini",
        headers=headers,
    )
    assert res.status_code == 200, res.get_json()
    data = res.get_json()["data"]
    assert data["window_days"] == 30
    assert len(data["by_model"]) == 1
    assert data["by_model"][0]["model"] == "openai/gpt-4o-mini"
    assert data["cost_cents"] == 7
    assert (
        data["by_provider"]["openai"]["models"]["openai/gpt-4o-mini"]["cost_cents"] == 7
    )


def test_idea_usage_endpoint(app, client):
    with app.app_context():
        inst = make_instance(293, "Usage")
        admin = make_user("usage-idea@t.test")
        admin.role = UserRole.ADMIN
        grant(admin, inst, ROLE_INSTANCE_ADMIN)
        prompt = PromptConfig(
            title="Usage",
            prompt_body="p",
            interval_minutes=60,
            model_name="openai/gpt-4o-mini",
            is_active=True,
            created_by_id=admin.id,
        )
        db.session.add(prompt)
        db.session.flush()
        idea = Idea(
            reference_code="IDEA-US1",
            prompt_title="T",
            raw_content="c",
            prompt_config_id=prompt.id,
            instance_id=inst.id,
        )
        db.session.add(idea)
        db.session.flush()
        run = PromptRun(
            instance_id=inst.id,
            idea_id=idea.id,
            action_type=None,
            triggered_by="manual",
            job_type="ai",
        )
        db.session.add(run)
        db.session.flush()
        _add_spend(
            inst.id,
            "openai",
            "openai/gpt-4o-mini",
            10,
            5,
            3,
            run_id=run.id,
        )
        idea_id = str(idea.id)
        iid = str(inst.id)

    headers = login(client, "usage-idea@t.test", iid)
    res = client.get(f"/api/v1/instances/{iid}/ideas/{idea_id}/usage", headers=headers)
    assert res.status_code == 200, res.get_json()
    data = res.get_json()["data"]
    assert data["idea_id"] == idea_id
    assert data["cost_cents"] == 3
    assert data["by_model"] == [
        {
            "provider": "openai",
            "model": "openai/gpt-4o-mini",
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "cost_cents": 3,
        }
    ]


def test_release_usage_endpoint(app, client):
    with app.app_context():
        inst = make_instance(294, "Usage")
        admin = make_user("usage-rel@t.test")
        admin.role = UserRole.ADMIN
        grant(admin, inst, ROLE_INSTANCE_ADMIN)
        parent = Idea(
            reference_code="IDEA-US2",
            prompt_title="T",
            raw_content="c",
            status=IdeaStatus.SCALE,
            created_by_id=admin.id,
        )
        db.session.add(parent)
        db.session.flush()
        rel = Release(parent_idea_id=parent.id, name="R1", instance_id=inst.id)
        db.session.add(rel)
        db.session.flush()
        child = Idea(
            reference_code="IDEA-US3",
            prompt_title="T2",
            raw_content="c2",
            status=IdeaStatus.SPARK,
            parent_id=parent.id,
            child_kind="bugfix",
            release_id=rel.id,
            instance_id=inst.id,
        )
        db.session.add(child)
        db.session.flush()
        run = PromptRun(
            instance_id=inst.id,
            idea_id=child.id,
            action_type=None,
            triggered_by="manual",
            job_type="ai",
        )
        db.session.add(run)
        db.session.flush()
        _add_spend(
            inst.id,
            "openai",
            "openai/gpt-4o-mini",
            10,
            5,
            3,
            run_id=run.id,
        )
        release_id = str(rel.id)
        iid = str(inst.id)

    headers = login(client, "usage-rel@t.test", iid)
    res = client.get(
        f"/api/v1/instances/{iid}/releases/{release_id}/usage", headers=headers
    )
    assert res.status_code == 200, res.get_json()
    data = res.get_json()["data"]
    assert data["release_id"] == release_id
    assert data["cost_cents"] == 3
