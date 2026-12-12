"""Diagnose endpoints must never surface a 500 to the UI."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import ManagedApp
from tests.integration.test_build import login, make_instance, seed_idea


def _idea(app, client, inst_number, email):
    with app.app_context():
        inst = make_instance(inst_number, "DG")
        idea = seed_idea(db, inst.id, email=email)
        iid, idea_id = inst.id, idea.id
    return iid, idea_id, login(client, email, str(iid))


def test_tests_diagnose_handles_bad_log_path(app, client):
    """A malformed log_path in the managed-app spec must not cause a 500."""
    iid, idea_id, headers = _idea(app, client, 120, "diag-bad@t.test")
    with app.app_context():
        db.session.add(
            ManagedApp(
                instance_id=iid,
                idea_id=idea_id,
                state="stopped",
                spec='{"log_path": "/tmp/not-a-real-log"}',
            )
        )
        db.session.commit()
    with patch("app.services.ollama_client.OllamaClient") as mock:
        mock.return_value = MagicMock()
        mock.return_value.generate_sync.return_value = {
            "response": "Likely a missing dependency."
        }
        res = client.post(f"/api/v1/ideas/{idea_id}/tests/diagnose", headers=headers)
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["data"]["diagnosis"]


def test_tests_diagnose_handles_llm_failure(app, client):
    iid, idea_id, headers = _idea(app, client, 121, "diag-llm@t.test")
    with patch("app.services.ollama_client.OllamaClient") as mock:
        mock.return_value = MagicMock()
        mock.return_value.generate_sync.side_effect = RuntimeError("engine down")
        res = client.post(f"/api/v1/ideas/{idea_id}/tests/diagnose", headers=headers)
    assert res.status_code == 200
    assert "Diagnosis failed" in res.get_json()["data"]["diagnosis"]


def _managed_app_with_log(app, client, inst_number, email, tmp_path, log_lines):
    iid, idea_id, headers = _idea(app, client, inst_number, email)
    log_path = tmp_path / "app.log"
    log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    with app.app_context():
        row = ManagedApp(
            instance_id=iid,
            idea_id=idea_id,
            state="failed",
            spec={"log_path": str(log_path)},
            log_path=str(log_path),
        )
        db.session.add(row)
        db.session.commit()
        app_id = str(row.id)
    return iid, app_id, headers


def test_managed_app_diagnose_sends_log_tail_and_sanitises_echo(app, client, tmp_path):
    """BUG.106: the prompt must carry log context (not just the last
    line), and an echoed `Unknown: <fragment>` reply must not be
    returned verbatim."""
    lines = [f"boot step {i} ok" for i in range(40)] + [
        "NameError: name '_re' is not defined"
    ]
    iid, app_id, headers = _managed_app_with_log(
        app, client, 122, "diag-tail@t.test", tmp_path, lines
    )
    captured = {}

    def fake_generate(_prompt_obj, prompt, **kwargs):
        captured["prompt"] = prompt
        return SimpleNamespace(text="Unknown: name '_re' is not defined")

    with patch(
        "app.services.llm_backends.generate_for_prompt", side_effect=fake_generate
    ):
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps/{app_id}/diagnose",
            headers=headers,
        )

    assert res.status_code == 200, res.get_json()
    diagnosis = res.get_json()["data"]["diagnosis"]
    assert "boot step 39 ok" in captured["prompt"]
    assert not diagnosis.startswith("Unknown:")
    assert diagnosis != lines[-1]


def test_managed_app_diagnose_replaces_bare_log_echo(app, client, tmp_path):
    """A diagnosis that is exactly the last log line becomes a plain
    explanation pointing at the log, never the raw fragment."""
    lines = ["starting", "NameError: name '_re' is not defined"]
    iid, app_id, headers = _managed_app_with_log(
        app, client, 123, "diag-echo@t.test", tmp_path, lines
    )
    with patch(
        "app.services.llm_backends.generate_for_prompt",
        return_value=SimpleNamespace(text=lines[-1]),
    ):
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps/{app_id}/diagnose",
            headers=headers,
        )

    assert res.status_code == 200, res.get_json()
    diagnosis = res.get_json()["data"]["diagnosis"]
    assert diagnosis != lines[-1]
    assert "failed to start" in diagnosis
