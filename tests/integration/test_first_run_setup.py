"""REQ.158: working defaults on first install without developer setup."""

from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import SystemSettings
from app.models.roles import ROLE_PERMISSIONS


def test_plain_user_can_run_actions_and_change_status():
    assert "run_actions" in ROLE_PERMISSIONS["USER"]
    assert "change_status" in ROLE_PERMISSIONS["USER"]
    assert "manage_config" not in ROLE_PERMISSIONS["USER"]


def test_bootstrap_pulls_missing_models_and_records_ready(app):
    from app.tasks.setup_tasks import bootstrap_models

    with app.app_context():
        settings = SystemSettings.get_instance()
        settings.ai_connections = {}
        db.session.commit()

        def fake_client(*a, **kw):
            client = MagicMock()
            tags = MagicMock()
            tags.json.return_value = {"models": [{"name": "gemma3:latest"}]}
            client.get.return_value = tags
            pull = MagicMock()
            pull.__enter__.return_value.iter_lines.return_value = [
                b'{"status":"success"}'
            ]
            client.stream.return_value = pull
            return client

        with patch("app.tasks.setup_tasks.OllamaClient", side_effect=fake_client):
            assert bootstrap_models.run() == "ready"
        state = (settings.ai_connections or {})["bootstrap"]
        assert state["state"] == "ready"
        assert "qwen2.5-coder:14b" in state["pulled"]
        assert "gemma3:latest" in state["pulled"]


def test_bootstrap_unavailable_is_plain_and_retryable(app):
    from app.tasks.setup_tasks import bootstrap_models

    with app.app_context():
        settings = SystemSettings.get_instance()
        settings.ai_connections = {}
        db.session.commit()
        with patch(
            "app.tasks.setup_tasks.OllamaClient.list_models_sync",
            side_effect=OSError("connection refused"),
        ):
            assert bootstrap_models.run() == "unavailable"
        state = (settings.ai_connections or {})["bootstrap"]
        assert state["state"] == "unavailable"
        assert "Ollama" in state["message"]
        assert "retry" in state["message"].lower()


def test_setup_status_and_retry_endpoints(app, auth_headers):
    with app.app_context():
        settings = SystemSettings.get_instance()
        settings.ai_connections = {
            "bootstrap": {
                "state": "ready",
                "models": ["gemma3:latest"],
                "pulled": ["gemma3:latest"],
                "message": "Ready — your AI models are installed.",
            }
        }
        db.session.commit()
    client = app.test_client()
    status = client.get("/api/v1/setup/status", headers=auth_headers)
    assert status.status_code == 200
    assert status.get_json()["data"]["ready"] is True
    with patch("app.tasks.setup_tasks.bootstrap_models.apply_async") as queued:
        retry = client.post("/api/v1/setup/retry", headers=auth_headers)
        assert retry.status_code == 202
        assert queued.call_count == 1


def test_compose_mounts_default_build_roots():
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((root / "docker-compose.yml").read_text())
    for name in (
        "web",
        "worker-ollama",
        "worker-code",
        "worker-opencode",
        "worker-default",
    ):
        svc = compose["services"][name]
        mounts = " ".join(svc.get("volumes") or [])
        assert "/app/projects" in mounts and "/builds" in mounts
        env = " ".join(svc.get("environment") or [])
        assert "OPENCODE_BUILD_ROOTS=/app/projects:/builds" in env
