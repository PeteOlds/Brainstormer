"""Gherkin user stories are generated, versioned and fed into context."""

import json
from unittest.mock import patch

from app.extensions import db
from app.models import Idea, IdeaDocument, IdeaStatus
from app.schemas.ollama_schemas import get_action_schema
from app.services.action_context import build_idea_context
from tests.integration.test_build import make_instance, seed_idea

PAYLOAD = {
    "stories": [
        {
            "id": "US-01",
            "title": "See ideas",
            "as_a": "product manager",
            "i_want": "a list of ideas",
            "so_that": "I can prioritise them",
            "acceptance_criteria": [
                "Given I am signed in When I open /ideas Then I see my ideas"
            ],
        }
    ]
}


def test_schema_registry_and_template():
    assert get_action_schema("USER_STORIES") is not None
    from app.services.prompt_templates import get_prompt_template

    rendered = get_prompt_template("USER_STORIES").render(
        ORIGINAL_IDEA_CONTENT="An idea app", SUPPORTING_MATERIAL="More"
    )
    assert "An idea app" in rendered
    assert "Given" in rendered


def test_action_stores_versioned_document_and_context(celery_app):
    from app.tasks.ollama_tasks import run_secondary_action

    with celery_app.app_context():
        inst = make_instance(231, "Stories")
        idea = seed_idea(db, inst.id, email="stories@t.test", status="SPARK")
        idea_id = str(idea.id)

    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(PAYLOAD)
            }
            run_secondary_action(idea_id, "USER_STORIES", run_id=None)
        doc = IdeaDocument.query.filter_by(
            idea_id=idea_id, kind="USER_STORIES", is_current=True
        ).one()
        assert "US-01: See ideas" in doc.content["markdown"]
        assert doc.content["stories"][0]["id"] == "US-01"
        context = build_idea_context(db.session.get(Idea, idea_id))
        assert "User Stories (acceptance criteria)" in context
        assert "US-01: See ideas" in context
