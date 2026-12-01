"""The three critical-analysis actions are registered and runnable."""

import json
from unittest.mock import patch

from app.extensions import db
from app.models import Idea, IdeaStatus, SecondaryActionResult
from app.schemas.ollama_schemas import (
    InversionOutput,
    MomTestOutput,
    PreMortemOutput,
    get_action_schema,
)
from app.services.prompt_templates import get_prompt_template
from app.services.secondary_actions import get_action, list_actions
from tests.integration.test_build import make_instance, seed_idea

KEYS = ("PRE_MORTEM", "INVERSION", "MOM_TEST")


def test_actions_are_registered_as_analysis():
    keys = {entry["key"] for entry in list_actions()}
    assert set(KEYS) <= keys
    for key in KEYS:
        assert get_action(key)["category"] == "analysis"
        assert get_action_schema(key) is not None


def test_prompt_templates_render_with_idea_context():
    for key in KEYS:
        rendered = get_prompt_template(key).render(
            ORIGINAL_IDEA_CONTENT="An app for teams",
            SUPPORTING_MATERIAL="Extra context",
        )
        assert "An app for teams" in rendered
        assert "OUTPUT JSON SCHEMA" in rendered


def test_schemas_accept_minimal_model_output():
    assert PreMortemOutput.model_validate_json('{"cause_of_death":"bad market"}')
    assert InversionOutput.model_validate_json('{"guardrails":["never do X"]}')
    assert MomTestOutput.model_validate_json('{"red_flags":["sounds cool"]}')


def test_pre_mortem_action_runs_and_stores_result(celery_app):
    from app.tasks.ollama_tasks import run_secondary_action

    with celery_app.app_context():
        inst = make_instance(199, "PreMortem")
        idea = seed_idea(db, inst.id, email="pre@t.test", status="SPARK")
        idea_id = str(idea.id)

    payload = {
        "cause_of_death": "No urgent problem",
        "tripwires": ["Week 2 return rate"],
    }
    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(payload)
            }
            run_secondary_action(idea_id, "PRE_MORTEM", run_id=None)
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="PRE_MORTEM"
        ).first()
        assert row is not None
        assert row.result_data["cause_of_death"] == "No urgent problem"
