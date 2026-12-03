"""Unattended-run defaults are present in prompts, stages and config."""

from app.models import STAGES, StageAIConfig
from app.models.stage_config import resolve_stage
from tests.integration.test_build import grant, login, make_instance, make_user


def test_prompts_tell_models_not_to_ask_questions():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for name in ("base", "prd_doc", "design_doc", "strict_retry"):
        text = (root / "app" / "prompt_templates" / f"{name}.txt").read_text()
        assert "AUTONOMOUS RUNS" in text
        assert "Do not ask" in text or "without asking" in text


def test_stage_defaults_include_autonomous_guideline(app):
    with app.app_context():
        assert (
            "Guide_Autonomous"
            in resolve_stage("missing-instance", "SPARK")["guidelines"]
        )
        db = __import__("app.extensions", fromlist=["db"]).db
        inst = make_instance(261, "Auto")
        db.session.add(
            StageAIConfig(
                instance_id=inst.id,
                stage="MAP",
                provider="ollama",
                guidelines=["Guide_Python"],
            )
        )
        db.session.commit()
        merged = resolve_stage(inst.id, "MAP")
        assert merged["provider"] == "ollama"
        assert set(merged["guidelines"]) == {"Guide_Autonomous", "Guide_Python"}


def test_apply_autonomous_defaults_endpoint(app, client):
    with app.app_context():
        db = __import__("app.extensions", fromlist=["db"]).db
        inst = make_instance(262, "Auto2")
        user = make_user("auto@t.test")
        grant(user, inst, "INSTANCE_ADMIN")
        db.session.commit()
        headers = login(client, "auto@t.test", inst.id)
        inst_id = str(inst.id)

    res = client.put(
        f"/api/v1/instances/{inst_id}/stage-config/autonomous", headers=headers
    )
    assert res.status_code == 200, res.get_json()
    assert {row["stage"] for row in res.get_json()["data"]["stages"]} == set(STAGES)
    with app.app_context():
        rows = StageAIConfig.query.filter_by(instance_id=inst_id).all()
        assert len(rows) == len(STAGES)
        assert all("Guide_Autonomous" in (r.guidelines or []) for r in rows)
