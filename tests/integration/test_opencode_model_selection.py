"""BUG.199 regression: OpenCode display-name -> catalogue-id chain.

The original defect slipped through because unit tests used fixtures where
the display name happened to slugify to the real id ("Big Pickle" ->
"opencode/big-pickle"), and nothing tested the whole path from the model
picker response through ``resolve_model`` to ``opencode_preflight``.

These tests use real-shaped catalogue entries whose display names do NOT
slugify to their ids, so a return to blind slugification fails immediately.
"""

from unittest.mock import patch

from flask import g

import app.services.opencode_backend as ob
from app.extensions import db
from app.models import Instance, InstanceAIConfig
from app.services import idea_helpers
from app.services.model_routing import resolve_model

# Representative entries from the live /api/model response (BUG.199).
CATALOGUE = [
    {"id": "opencode/big-pickle", "name": "Big Pickle"},
    {"id": "opencode/crux-alpha-free", "name": "Crux-Alpha Free"},
    {
        "id": "opencode/deepseek-v4.1-flash-free",
        "name": "DeepSeek V4.1 Flash 1214 Free",
    },
    {"id": "opencode/flint-v1.1-free", "name": "Flint 1.1 Free"},
    {"id": "opencode/hy4-flash-free", "name": "Hy4.1 flash Free"},
    {"id": "opencode/iceman-free", "name": "Iceman Free"},
    {"id": "opencode/mimo-v2.6-flash-free", "name": "MiMo-V2.6-Flash Free"},
    {"id": "opencode/muse-ember-1.1-free", "name": "Muse Ember 1.1 Free"},
]
ENDPOINT = "http://opencode.example:4096"


def _patch_catalogue(monkeypatch, entries=CATALOGUE):
    monkeypatch.setattr(ob.shutil, "which", lambda binary: "/usr/bin/opencode")
    monkeypatch.setattr(ob, "_attach_url", lambda endpoint=None: ENDPOINT)
    monkeypatch.setattr(
        ob, "list_server_models", lambda url, provider="opencode": list(entries)
    )


def _instance_with_opencode_endpoint(app):
    inst = Instance(number=199, name="OpenCode picker", is_free=False)
    db.session.add(inst)
    db.session.flush()
    db.session.add(
        InstanceAIConfig(instance_id=inst.id, provider="opencode", endpoint=ENDPOINT)
    )
    db.session.commit()
    g.instance_id = inst.id
    return inst


def test_every_catalogue_display_name_resolves_and_passes_preflight(app, monkeypatch):
    """Every picker label must map to its real id and clear preflight."""
    _patch_catalogue(monkeypatch)
    with app.app_context():
        inst = _instance_with_opencode_endpoint(app)
        for entry in CATALOGUE:
            route = resolve_model(
                instance_id=inst.id,
                action_type="BUILD_CODE",
                provider_override="opencode",
                model_override=entry["name"],
            )
            assert route.provider == "opencode", entry
            assert route.model == entry["id"], entry
            assert ob.opencode_preflight(route.model, endpoint=ENDPOINT) is None, entry
            assert (
                ob.opencode_preflight(entry["name"], endpoint=ENDPOINT) is None
            ), entry


def test_mismatched_display_name_slug_is_rejected_by_preflight(monkeypatch):
    """Guard against fixtures that hide the BUG.199 failure mode."""
    _patch_catalogue(monkeypatch)
    err = ob.opencode_preflight("opencode/hy4.1-flash-free", endpoint=ENDPOINT)
    assert err and "not available on the OpenCode server" in err
    assert "opencode/hy4-flash-free" in err


def test_models_endpoint_returns_id_and_name_objects(app, monkeypatch, admin_client):
    """The API shape that Flutter's run dialog consumes."""
    _patch_catalogue(monkeypatch)
    app.config["OPENCODE_SERVER_URL"] = ENDPOINT
    res = admin_client.get("/api/v1/ollama/models?provider=opencode")
    assert res.status_code == 200, res.get_json()
    models = res.get_json()["data"]["models"]
    assert {"id": "opencode/hy4-flash-free", "name": "Hy4.1 flash Free"} in models
    assert all(isinstance(m, dict) and "id" in m and "name" in m for m in models)


def test_enqueue_build_with_display_name_records_real_model(app, monkeypatch):
    """BUG.199 end-to-end: picker display name -> PromptRun.model -> task."""
    from app.models import Idea, PromptRun

    _patch_catalogue(monkeypatch)
    with app.app_context():
        inst = _instance_with_opencode_endpoint(app)
        idea = Idea(
            instance_id=inst.id,
            reference_code="IDEA-5799-GUARD",
            prompt_title="Picker regression",
            raw_content="Build me an app",
            status="SCALE",
        )
        db.session.add(idea)
        db.session.commit()

        fake_target = type("T", (), {"id": "11111111-1111-4111-8111-111111111111"})()
        with (
            patch(
                "app.services.build_targets.resolve_build_target",
                return_value=(fake_target, None),
            ),
            patch("app.tasks.enqueue_generation") as enqueue,
        ):
            enqueue.return_value = type("R", (), {"id": "task-199"})()
            _task_id, run_id, err = idea_helpers._enqueue_action(
                idea,
                "BUILD_CODE",
                {
                    "provider_override": "opencode",
                    "model_override": "Hy4.1 flash Free",
                },
            )
        assert err is None
        run = db.session.get(PromptRun, run_id)
        assert run.provider == "opencode"
        assert run.model == "opencode/hy4-flash-free"
        assert run.queue == "opencode"
        # The queued task re-resolves the same display name to the real ID
        # before running preflight.
        kwargs = enqueue.call_args.args[2]
        task_route = resolve_model(
            idea=idea,
            action_type="BUILD_CODE",
            provider_override=kwargs["provider_override"],
            model_override=kwargs["model_override"],
        )
        assert task_route.model == "opencode/hy4-flash-free"
        assert ob.opencode_preflight(task_route.model, endpoint=ENDPOINT) is None
