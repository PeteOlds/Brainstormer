"""Dependency repair and verification recovery helpers."""

import json

from app.extensions import db
from app.models import Idea, SecondaryActionResult
from app.services.build_dependencies import check_requirements, repair_requirements
from app.services.verification_guide import classify_failure
from tests.integration.test_build import grant, login, make_instance, make_user


def test_detects_and_repairs_flask_werkzeug_mismatch():
    text = "Flask==2.0.1\nSQLAlchemy==1.4.22\nflask_sqlalchemy\n"
    problems = check_requirements(text)
    assert any("Werkzeug <3" in p for p in problems)
    fixed, warnings = repair_requirements(text)
    assert "Werkzeug>=2.0,<3" in fixed
    assert warnings
    # Idempotent: repairing twice does not duplicate the constraint.
    fixed2, warnings2 = repair_requirements(fixed)
    assert fixed2.strip() == fixed.strip()
    assert not any("Werkzeug <3" in w for w in warnings2)


def test_classifies_dependency_failure():
    guide = classify_failure(
        "The app exited immediately",
        "ImportError: cannot import name 'url_quote' from 'werkzeug.urls'",
    )
    assert guide["failure_kind"] == "dependency_conflict"
    assert guide["suggested_requirements"] == ["Werkzeug>=2.0,<3"]
    assert len(guide["next_steps"]) >= 2


def test_build_preview_repairs_and_records_warning(celery_app, tmp_path):
    from app.tasks.ollama_tasks import run_secondary_action
    from tests.integration.test_build import (
        MANIFEST,
        seed_design,
        seed_idea,
        seed_target,
    )

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(251, "Repair")
        idea = seed_idea(db, inst.id, email="repair@t.test", status="SHIP")
        seed_design(idea)
        seed_target(inst.id, path=str(tmp_path))
        idea_id = str(idea.id)
        manifest = json.loads(json.dumps(MANIFEST))
        manifest["files"] = [
            f
            for f in manifest["files"]
            if not str(f.get("path", "")).endswith("requirements.txt")
        ]
        manifest["files"].append(
            {
                "path": "requirements.txt",
                "content": "Flask==2.0.1\nSQLAlchemy==1.4.22\nflask_sqlalchemy\n",
            }
        )

    from unittest.mock import patch

    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(manifest)
            }
            run_secondary_action(idea_id, "BUILD_CODE", run_id=None)
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea.id, action_type="BUILD_CODE", is_current=True
        ).one()
        req = next(
            f
            for f in row.result_data["files"]
            if str(f["path"]).endswith("requirements.txt")
        )
        assert "Werkzeug>=2.0,<3" in req["content"]
        assert row.result_data.get("dependency_warnings")


def test_classifies_sqlite_column_type_failure():
    """BUG.167: SQLite compile errors are repairable, not 'unknown'."""
    guide = classify_failure(
        "The app exited immediately",
        "sqlalchemy.exc.CompileError: (in table 'image', column 'tags'): "
        "Compiler <SQLiteTypeCompiler> can't render element of type ARRAY",
    )
    assert guide["failure_kind"] == "sqlite_type"
    assert "SQLite" in str(guide["cause"])
    assert len(guide["next_steps"]) >= 2
