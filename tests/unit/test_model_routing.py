"""REQ.134: capability model role resolver and queue selection."""

import uuid

from app.extensions import db
from app.models import (
    Idea,
    Instance,
    ModelRoleConfig,
    PromptConfig,
    StageAIConfig,
    User,
    UserRole,
)
from app.services.model_routing import (
    MODEL_ROLES,
    queue_for,
    resolve_model,
    role_for_action,
)


def _world(app):
    inst = Instance(number=143, name="Routing", is_free=False)
    db.session.add(inst)
    db.session.flush()
    user = User(email="routing@t.test", role=UserRole.ADMIN)
    user.set_password("password123")
    db.session.add(user)
    db.session.flush()
    prompt = PromptConfig(
        title="P",
        prompt_body="make ideas",
        interval_minutes=60,
        model_name="prompt-model",
        provider="ollama",
        created_by_id=user.id,
        instance_id=inst.id,
    )
    db.session.add(prompt)
    db.session.flush()
    idea = Idea(
        reference_code="IDEA-R134",
        prompt_title="T",
        raw_content="c",
        status="SHIP",
        prompt_config_id=prompt.id,
        instance_id=inst.id,
    )
    db.session.add(idea)
    db.session.flush()
    return user, prompt, idea


def test_role_for_action_uses_registry_metadata():
    assert role_for_action("BUILD_CODE") == "code"
    assert role_for_action("BUILD_REVIEW") == "analysis"
    assert role_for_action("PRD_DOC") == "analysis"
    assert role_for_action("REFINE") == "analysis"
    assert role_for_action("UNKNOWN_THING") == "analysis"
    assert role_for_action(None) == "analysis"


def test_role_wins_over_stage_and_prompt_and_keeps_params(app):
    with app.app_context():
        user, prompt, idea = _world(app)
        db.session.add_all(
            [
                StageAIConfig(
                    instance_id=idea.instance_id,
                    stage="SHIP",
                    provider="ollama",
                    model_name="stage-model",
                    temperature=0.8,
                ),
                ModelRoleConfig(
                    instance_id=idea.instance_id,
                    role="code",
                    provider="openai",
                    model_name="gpt-4o",
                    fallback_model="gpt-4o-mini",
                    temperature=0.1,
                    num_predict=2000,
                    skills=["python"],
                    guidelines=["Guide_Code"],
                ),
            ]
        )
        db.session.commit()

        route = resolve_model(idea=idea, action_type="BUILD_CODE")
        assert route.role == "code"
        assert route.provider == "openai"
        assert route.model == "gpt-4o"
        assert route.fallback_model == "gpt-4o-mini"
        assert route.config["temperature"] == 0.1
        assert route.config["num_predict"] == 2000
        assert route.config["skills"] == ["python"]
        # role set -> role config supplies fields; stage temp is overridden
        assert route.config["temperature"] != 0.8

        # explicit per-run override beats role/release/stage/prompt
        overridden = resolve_model(
            idea=idea,
            action_type="BUILD_CODE",
            provider_override="gemini",
            model_override="gemini-2.0-flash",
        )
        assert overridden.provider == "gemini"
        assert overridden.model == "gemini-2.0-flash"


def test_unset_role_falls_back_to_stage_then_prompt(app):
    with app.app_context():
        user, prompt, idea = _world(app)
        # No role row: stage wins over prompt (existing behaviour).
        route = resolve_model(idea=idea, action_type="PRD_DOC")
        assert route.role == "analysis"
        assert route.provider == "ollama"
        assert route.model == "prompt-model"

        db.session.add(
            StageAIConfig(
                instance_id=idea.instance_id,
                stage="SHIP",
                provider="ollama",
                model_name="stage-model",
            )
        )
        db.session.commit()
        route = resolve_model(idea=idea, action_type="PRD_DOC")
        assert route.model == "stage-model"

        # Role row with blank provider/model inherits the rest; null
        # fields do not erase lower layers.
        db.session.add(
            ModelRoleConfig(
                instance_id=idea.instance_id,
                role="analysis",
                provider=None,
                model_name=None,
                temperature=0.25,
            )
        )
        db.session.commit()
        route = resolve_model(idea=idea, action_type="PRD_DOC")
        assert route.model == "stage-model"
        assert route.config["temperature"] == 0.25

        # chat role is independent of the analysis role.
        chat_route = resolve_model(idea=idea, role="chat")
        assert chat_route.role == "chat"
        assert chat_route.model == "stage-model"


def test_opencode_model_normalised_and_queue_selection(app):
    with app.app_context():
        user, prompt, idea = _world(app)
        db.session.add(
            ModelRoleConfig(
                instance_id=idea.instance_id,
                role="code",
                provider="opencode",
                model_name="Beam Free",
            )
        )
        db.session.commit()
        route = resolve_model(idea=idea, action_type="BUILD_CODE")
        assert route.provider == "opencode"
        assert route.model == "opencode/beam-free"
        assert route.queue == "opencode"
        assert queue_for("openai", "analysis") == "ollama"
        assert queue_for("ollama", "utility") == "ollama"
        assert queue_for("opencode", "code") == "opencode"
        assert queue_for("ollama", "code") == "code"
        assert queue_for("openai", "code") == "code"


def test_model_roles_tuple_is_complete():
    assert MODEL_ROLES == ("code", "analysis", "chat", "utility")


def test_role_context_and_chat_output_caps():
    """REQ.134 slice 3: per-role context and output budgets."""
    from types import SimpleNamespace

    from app.services.chat import _chat_options
    from app.services.model_routing import context_chars_for, num_predict_for

    assert context_chars_for("analysis") == 12000
    assert context_chars_for("code") == 8000
    assert context_chars_for("utility") == 4000
    assert num_predict_for("chat") == 1500
    assert _chat_options(SimpleNamespace(num_predict=None), 0.7)["num_predict"] == 1500
    assert (
        _chat_options(SimpleNamespace(num_predict=2500, num_ctx=8192), 0.7)[
            "num_predict"
        ]
        == 2500
    )
    assert (
        _chat_options(SimpleNamespace(num_predict=None), 0.3, floor=4000)["num_predict"]
        == 4000
    )


def test_opencode_display_name_resolves_via_catalogue(app, monkeypatch):
    """BUG.199: "Hy4.1 flash Free" is opencode/hy4-flash-free, not a slug."""
    import app.services.opencode_backend as ob
    from app.models import InstanceAIConfig

    catalog = [
        {"id": "opencode/hy4-flash-free", "name": "Hy4.1 flash Free"},
        {"id": "opencode/big-pickle", "name": "Big Pickle"},
    ]
    monkeypatch.setattr(
        ob, "list_server_models", lambda url, provider="opencode": catalog
    )
    with app.app_context():
        user, prompt, idea = _world(app)
        db.session.add(
            InstanceAIConfig(
                instance_id=idea.instance_id,
                provider="opencode",
                endpoint="http://opencode.example:4096",
            )
        )
        db.session.commit()
        route = resolve_model(
            idea=idea,
            action_type="BUILD_CODE",
            provider_override="opencode",
            model_override="Hy4.1 flash Free",
        )
        assert route.provider == "opencode"
        assert route.model == "opencode/hy4-flash-free"
        # Fully qualified ids pass through untouched.
        assert (
            resolve_model(
                idea=idea,
                action_type="BUILD_CODE",
                provider_override="opencode",
                model_override="opencode/big-pickle",
            ).model
            == "opencode/big-pickle"
        )
        # Unknown display names are left bare for preflight to reject clearly.
        assert (
            resolve_model(
                idea=idea,
                action_type="BUILD_CODE",
                provider_override="opencode",
                model_override="Hy9.9 imaginary Free",
            ).model
            == "Hy9.9 imaginary Free"
        )
        # No catalogue: keep the legacy slug fallback.
        monkeypatch.setattr(
            ob, "list_server_models", lambda url, provider="opencode": []
        )
        assert (
            resolve_model(
                idea=idea,
                action_type="BUILD_CODE",
                provider_override="opencode",
                model_override="Hy4.1 flash Free",
            ).model
            == "opencode/hy4.1-flash-free"
        )


def test_detached_idea_falls_back_cleanly(app):
    """BUG.169: a detached Idea must not break route resolution."""
    with app.app_context():
        user, prompt, idea = _world(app)
        db.session.commit()
        db.session.refresh(idea)
        db.session.expunge(idea)
        route = resolve_model(idea=idea, role="chat")
        assert route.provider == "ollama"
        assert route.model
