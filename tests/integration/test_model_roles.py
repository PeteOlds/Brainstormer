"""REQ.134: per-instance model role API, copy-on-create and routing."""

from unittest.mock import patch

from app.extensions import db
from app.models import (
    Idea,
    Instance,
    Membership,
    ModelRoleConfig,
    PromptConfig,
    PromptRun,
    User,
    UserRole,
)


def _setup(number=140, email="roles@t.test"):
    inst = Instance(number=number, name=f"Roles {number}", is_free=False)
    db.session.add(inst)
    db.session.flush()
    admin = User(email=email, role=UserRole.ADMIN)
    admin.set_password("password123")
    db.session.add(admin)
    db.session.flush()
    db.session.add(
        Membership(user_id=admin.id, instance_id=inst.id, role="INSTANCE_ADMIN")
    )
    db.session.commit()
    return inst, admin


def _login(client, email, iid):
    res = client.post(
        "/api/v1/login",
        json={"email": email, "password": "password123", "instance_id": str(iid)},
    )
    assert res.status_code == 200, res.get_json()
    return {"Authorization": f"Bearer {res.get_json()['data']['access_token']}"}


def test_model_roles_crud_and_validation(app, client):
    with app.app_context():
        inst, admin = _setup()
        iid, email = str(inst.id), admin.email

    headers = _login(client, email, iid)
    res = client.get(f"/api/v1/instances/{iid}/model-roles", headers=headers)
    assert res.status_code == 200
    roles = res.get_json()["data"]["roles"]
    assert [r["role"] for r in roles] == ["code", "analysis", "chat", "utility"]
    assert all("model_name" not in r for r in roles)

    # Any configured-provider value is accepted (not just Ollama).
    res = client.put(
        f"/api/v1/instances/{iid}/model-roles",
        headers=headers,
        json={
            "role": "code",
            "provider": "openai",
            "model_name": "gpt-4o",
            "fallback_model": "gpt-4o-mini",
            "temperature": 0.2,
            "num_predict": 3000,
        },
    )
    assert res.status_code == 200, res.get_json()
    saved = res.get_json()["data"]["model_role"]
    assert saved["provider"] == "openai"
    assert saved["model_name"] == "gpt-4o"
    assert saved["fallback_model"] == "gpt-4o-mini"
    assert saved["temperature"] == 0.2

    res = client.put(
        f"/api/v1/instances/{iid}/model-roles",
        headers=headers,
        json={
            "role": "analysis",
            "provider": "gemini",
            "model_name": "gemini-2.0-flash",
        },
    )
    assert res.status_code == 200, res.get_json()

    for bad in (
        {"role": "bogus", "provider": "ollama", "model_name": "x"},
        {"role": "code", "provider": "bogus", "model_name": "x"},
        {"role": "code", "provider": "ollama", "num_ctx": 16},
        {"role": "code", "provider": "ollama", "temperature": 5},
        {"role": "code", "provider": "ollama", "skills": "nope"},
        {"role": "code", "provider": "opencode", "model_name": "no-slash"},
    ):
        res = client.put(
            f"/api/v1/instances/{iid}/model-roles", headers=headers, json=bad
        )
        assert res.status_code == 400, (bad, res.get_json())

    # Clearing a field with null works (inherits lower layer again).
    res = client.put(
        f"/api/v1/instances/{iid}/model-roles",
        headers=headers,
        json={"role": "analysis", "model_name": None},
    )
    assert res.status_code == 200
    assert res.get_json()["data"]["model_role"]["model_name"] is None


def test_copy_on_create_copies_model_roles(app):
    from app.services import instances as instance_svc

    with app.app_context():
        template = Instance(number=1, name="Template")
        db.session.add(template)
        db.session.flush()
        db.session.add_all(
            [
                ModelRoleConfig(
                    instance_id=template.id,
                    role="code",
                    provider="opencode",
                    model_name="opencode/beam-free",
                    fallback_model="qwen2.5-coder:7b-instruct",
                ),
                ModelRoleConfig(
                    instance_id=template.id,
                    role="analysis",
                    provider="ollama",
                    model_name="gemma3:14b",
                    temperature=0.3,
                ),
            ]
        )
        db.session.commit()
        new = instance_svc.create_instance(141, "Child")
        roles = {r.role: r for r in ModelRoleConfig.query.filter_by(instance_id=new.id)}
        assert set(roles) == {"code", "analysis"}
        assert roles["code"].provider == "opencode"
        assert roles["code"].model_name == "opencode/beam-free"
        assert roles["analysis"].temperature == 0.3


def test_enqueue_action_uses_role_provider_and_model(app):
    from app.services import idea_helpers

    with app.app_context():
        inst, admin = _setup(142, "roles-enqueue@t.test")
        prompt = PromptConfig(
            title="P",
            prompt_body="body",
            interval_minutes=60,
            model_name="prompt-model",
            provider="ollama",
            created_by_id=admin.id,
            instance_id=inst.id,
        )
        db.session.add(prompt)
        db.session.flush()
        idea = Idea(
            reference_code="IDEA-R142",
            prompt_title="T",
            raw_content="c",
            status="SHIP",
            prompt_config_id=prompt.id,
            instance_id=inst.id,
        )
        db.session.add(idea)
        db.session.flush()
        db.session.add(
            ModelRoleConfig(
                instance_id=inst.id,
                role="analysis",
                provider="openai",
                model_name="gpt-4o",
            )
        )
        db.session.commit()

        with patch("app.tasks.enqueue_generation") as enqueue:
            enqueue.return_value = type("R", (), {"id": "task-1"})()
            _task_id, run_id, err = idea_helpers._enqueue_action(idea, "REFINE", {})
        assert err is None
        run = db.session.get(PromptRun, run_id)
        assert run.provider == "openai"
        assert run.model == "gpt-4o"
        assert run.queue == "ollama"
        assert run.job_id == "task-1"  # BUG.200: correlate with Celery task
        assert enqueue.call_args.args[3] == "openai"
