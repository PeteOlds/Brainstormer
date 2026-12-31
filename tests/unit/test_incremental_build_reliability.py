"""Regression tests for incremental preview and design-context failures."""

import json
from unittest.mock import patch

from app.extensions import db
from app.models import (
    Idea,
    Instance,
    InstanceBuildTarget,
    PromptRun,
    SecondaryActionResult,
)
from app.services.build_agents import render_agents_md
from app.services.build_service import repo_map_context

DESIGN_JSON = {
    "architecture": "Flask backend with SQLite and a small HTML client.",
    "screens": "Home screen with an import form.",
    "data_model": "Import: id, filename.",
    "api_contracts": "POST /api/import imports a CSV file.",
    "build_notes": "Keep the existing routes working.",
    "screen_specs": [{"name": "ImportScreen", "purpose": "Upload a CSV"}],
    "endpoint_specs": [
        {"method": "POST", "path": "/api/import", "response": "Import ID"}
    ],
}


def _seed(app, tmp_path):
    inst = Instance(number=997, name="Recurrence")
    db.session.add(inst)
    db.session.flush()
    idea = Idea(
        instance_id=inst.id,
        reference_code="IDEA-9970",
        prompt_title="Incremental fix",
        raw_content="Fix the import screen.",
    )
    db.session.add(idea)
    db.session.flush()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "models.py").write_text("db = None\n")
    (tmp_path / "src" / "app.py").write_text(
        "from flask import Flask\napp = Flask(__name__)\n"
        "@app.route('/api/table')\ndef table():\n    return {'rows': []}\n"
    )
    target = InstanceBuildTarget(
        instance_id=inst.id, name="IDEA-9970", path=str(tmp_path)
    )
    db.session.add(target)
    db.session.commit()
    return idea, target, inst


def test_mixed_python_and_frontend_package_reports_python_stack():
    content = render_agents_md(
        [
            {"path": "requirements.txt", "content": "Flask>=3"},
            {"path": "src/app.py", "content": "print(1)"},
            {
                "path": "frontend/package.json",
                "content": '{"scripts": {"build": "vite build"}}',
            },
        ],
        "IDEA-5799",
    )
    assert "Python (Flask-style app)" in content
    assert "python -m pytest -q" in content
    assert "npm start" not in content


def test_repo_map_context_shows_layout_and_routes(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        "from flask import Flask\napp = Flask(__name__)\n"
        "@app.route('/api/table')\ndef table():\n    return {}\n"
    )
    text = repo_map_context(str(tmp_path))
    assert "src/app.py" in text
    assert "@app.route('/api/table')" in text
    assert "def table" in text


def test_preview_allows_import_of_existing_repo_module(celery_app, tmp_path):
    """Preview lint must recognise modules already on disk (confirm-write does)."""
    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        idea, target, _inst = _seed(celery_app, tmp_path)
        run = PromptRun(
            instance_id=idea.instance_id,
            action_type="BUILD_CODE",
            triggered_by="manual",
            idea_id=idea.id,
        )
        db.session.add(run)
        db.session.commit()
        manifest = {
            "summary": "Incremental slice that keeps the existing screen and fixes the action.",
            "files": [
                {
                    "path": "app.py",
                    "content": (
                        "from flask import Flask\n"
                        "from src.models import db\n"
                        "app = Flask(__name__)\n"
                        "@app.route('/')\n"
                        "def home():\n    return 'ok'\n"
                    ),
                }
            ],
        }
        from app.tasks.ollama_tasks import run_secondary_action

        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(manifest)
            }
            run_secondary_action(
                str(idea.id),
                "BUILD_CODE",
                extra_context={"target_id": str(target.id), "build_stage": 1},
                run_id=str(run.id),
            )
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea.id, action_type="BUILD_CODE", is_current=True
        ).one()
        assert row.result_data["written"] is False
        assert row.result_data["files"][0]["path"] == "app.py"


def test_design_doc_prompt_receives_existing_repo_map(celery_app, tmp_path):
    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        idea, target, _inst = _seed(celery_app, tmp_path)
        run = PromptRun(
            instance_id=idea.instance_id,
            action_type="DESIGN_DOC",
            triggered_by="manual",
            idea_id=idea.id,
        )
        db.session.add(run)
        db.session.commit()
        prompts = []

        def _generate(**kwargs):
            prompts.append(kwargs["prompt"])
            return {"response": json.dumps(DESIGN_JSON)}

        from app.tasks.ollama_tasks import run_secondary_action

        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.side_effect = _generate
            run_secondary_action(
                str(idea.id),
                "DESIGN_DOC",
                extra_context={"target_id": str(target.id)},
                run_id=str(run.id),
            )
        assert prompts, "expected a DESIGN_DOC model call"
        assert "### EXISTING REPO" in prompts[0]
        assert "src/app.py" in prompts[0]
        assert "@app.route('/api/table')" in prompts[0]
