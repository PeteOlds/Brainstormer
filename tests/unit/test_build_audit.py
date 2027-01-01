"""Adversarial diff reviewer gate (REQ.151)."""

import json
import uuid
from unittest.mock import patch

from app.extensions import db
from app.models import (
    Comment,
    Idea,
    Instance,
    PromptRun,
    PromptRunStatus,
    SecondaryActionResult,
)
from app.models.idea_test import TestRun, TestRunStatus, TestStatus
from app.schemas.ollama_schemas import BuildAuditOutput, validate_ollama_output
from app.services.build_audit import (
    audit_block_reasons,
    audit_context_for_preview,
    findings_for_preview,
    store_audit_findings,
)
from app.services.build_review_context import (
    build_review_context,
    manifest_diff_context,
)
from app.services.model_routing import queue_for, resolve_model, role_for_action

OLD_APP = "from flask import Flask\napp = Flask(__name__)\n@app.route('/')\ndef home():\n    return 'ok'\n"
NEW_APP = "from flask import Flask\napp = Flask(__name__)\n@app.route('/')\ndef home():\n    return 'new'\n"


def test_manifest_diff_context_is_bounded_and_labels_new_files(tmp_path):
    (tmp_path / "app.py").write_text(OLD_APP)
    files = [
        {"path": "app.py", "content": NEW_APP},
        {"path": "new_helper.py", "content": "VALUE = 1\n"},
    ]
    text = manifest_diff_context(str(tmp_path), files)
    assert "### DIFF" in text
    assert "-    return 'ok'" in text
    assert "+    return 'new'" in text
    assert "+++ b/new_helper.py (NEW FILE)" in text
    assert "+VALUE = 1" in text
    small = manifest_diff_context(str(tmp_path), files, max_lines=2, max_chars=80)
    assert "truncated" in small
    assert len(small) < 200


def test_audit_schema_and_role_routing():
    parsed = validate_ollama_output(
        "BUILD_AUDIT",
        json.dumps(
            {
                "verdict": "block",
                "regressions": ["GET /api/items removed"],
                "hazards": ["DATABASE_URL used instead of SQLALCHEMY_DATABASE_URI"],
                "test_gaps": ["no check for /api/items"],
                "summary": "Contract route dropped.",
            }
        ),
    )
    assert isinstance(parsed, BuildAuditOutput)
    assert parsed.verdict == "block"
    assert role_for_action("BUILD_AUDIT") == "analysis"
    assert queue_for("ollama", role_for_action("BUILD_AUDIT")) == "ollama"
    assert queue_for("ollama", role_for_action("BUILD_CODE")) == "code"
    from app.services.secondary_actions import get_action

    entry = get_action("BUILD_AUDIT")
    assert entry is not None
    assert entry["category"] == "analysis"
    assert entry["model_role"] == "analysis"


def test_audit_context_includes_diff_contract_requirements_and_tests(app, tmp_path):
    (tmp_path / "app.py").write_text(OLD_APP)
    with app.app_context():
        inst = Instance(number=992, name="Audit")
        db.session.add(inst)
        db.session.flush()
        idea = Idea(
            instance_id=inst.id,
            reference_code="IDEA-9920",
            prompt_title="Audit me",
            raw_content="Fix the home page.",
        )
        db.session.add(idea)
        db.session.flush()
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="DESIGN_DOC",
                model_used="m",
                provider_used="ollama",
                result_data={
                    "endpoint_specs": [{"method": "GET", "path": "/api/items"}],
                    "file_plan": [
                        {"path": "app.py", "action": "modify", "purpose": "Fix home"}
                    ],
                    "non_goals": ["Do not change auth"],
                },
                version=1,
                is_current=True,
                instance_id=inst.id,
            )
        )
        from app.models import User

        user = User(email="audit@example.com")
        user.set_password("password123")
        db.session.add(user)
        db.session.flush()
        db.session.add(
            Comment(
                idea_id=idea.id,
                instance_id=inst.id,
                user_id=user.id,
                body="Keep the existing /api/items endpoint working.",
                scope="idea",
            )
        )
        db.session.commit()
        context = audit_context_for_preview(
            idea,
            {
                "files": [{"path": "app.py", "content": NEW_APP}],
                "tests": [{"name": "UI: home loads", "test_type": "e2e"}],
            },
            str(tmp_path),
        )
        assert "### DIFF" in context
        assert "+    return 'new'" in context
        assert "### Design contract" in context
        assert "### Slice plan" in context
        assert "Do not change auth" in context
        assert "Keep the existing /api/items endpoint" in context
        assert "UI: home loads" in context


def test_findings_storage_and_ordered_block_reasons(app):
    with app.app_context():
        inst = Instance(number=993, name="Findings")
        db.session.add(inst)
        db.session.flush()
        idea = Idea(
            instance_id=inst.id,
            reference_code="IDEA-9930",
            prompt_title="Findings",
            raw_content="Fix it",
        )
        db.session.add(idea)
        db.session.flush()
        preview = SecondaryActionResult(
            idea_id=idea.id,
            action_type="BUILD_CODE",
            model_used="qwen2.5-coder:14b",
            provider_used="ollama",
            result_data={"summary": "draft", "files": []},
            version=1,
            is_current=True,
            instance_id=inst.id,
        )
        db.session.add(preview)
        db.session.commit()
        findings = store_audit_findings(
            preview,
            BuildAuditOutput(
                verdict="block",
                regressions=["GET /api/items removed"],
                hazards=["Unsafe path"],
                test_gaps=["Missing check"],
                summary="Blocked",
            ),
            "gemma3:latest",
            "ollama",
        )
        assert findings["audited_model"] == "gemma3:latest"
        assert findings["verdict"] == "block"
        assert findings_for_preview(preview) == findings
        reasons = audit_block_reasons(findings)
        assert reasons == [
            "regression: GET /api/items removed",
            "hazard: Unsafe path",
            "test gap: Missing check",
        ]


def test_confirm_write_refuses_blocked_preview(app, tmp_path):
    from app.models import InstanceBuildTarget
    from app.tasks.ollama_tasks import _write_confirmed_build

    with app.app_context():
        inst = Instance(number=994, name="Blocked")
        db.session.add(inst)
        db.session.flush()
        idea = Idea(
            instance_id=inst.id,
            reference_code="IDEA-9940",
            prompt_title="Blocked",
            raw_content="Fix it",
        )
        db.session.add(idea)
        db.session.flush()
        target = InstanceBuildTarget(
            instance_id=inst.id, name="IDEA-9940", path=str(tmp_path)
        )
        db.session.add(target)
        db.session.flush()
        preview = SecondaryActionResult(
            idea_id=idea.id,
            action_type="BUILD_CODE",
            model_used="m",
            provider_used="ollama",
            result_data={
                "summary": "A complete draft preview for the blocked audit test.",
                "written": False,
                "files": [
                    {
                        "path": "app.py",
                        "content": "from flask import Flask\napp = Flask(__name__)\n",
                    }
                ],
                "tests": [],
            },
            version=1,
            is_current=True,
            target_id=str(target.id),
            target_name=target.name,
            instance_id=inst.id,
        )
        db.session.add(preview)
        db.session.commit()
        store_audit_findings(
            preview,
            {"verdict": "block", "regressions": ["GET /api/items removed"]},
            "gemma3",
            "ollama",
        )
        with patch("app.tasks.ollama_tasks._record_failure") as fail:
            _write_confirmed_build(idea, target, str(tmp_path), None)
        assert fail.called
        assert "<BUILD_AUDIT>" in str(fail.call_args[0][1])
        assert not (tmp_path / "app.py").exists()


def test_audit_fail_open_records_unavailable_findings(app):
    from app.tasks.ollama_tasks import _audit_fail_open

    with app.app_context():
        inst = Instance(number=995, name="FailOpen")
        db.session.add(inst)
        db.session.flush()
        idea = Idea(
            instance_id=inst.id,
            reference_code="IDEA-9950",
            prompt_title="Fail open",
            raw_content="Fix it",
        )
        db.session.add(idea)
        db.session.flush()
        preview = SecondaryActionResult(
            idea_id=idea.id,
            action_type="BUILD_CODE",
            model_used="m",
            provider_used="ollama",
            result_data={"summary": "draft", "files": []},
            version=1,
            is_current=True,
            instance_id=inst.id,
        )
        db.session.add(preview)
        db.session.commit()
        _audit_fail_open(
            idea,
            {"preview_id": str(preview.id)},
            None,
            "gemma3",
            "ollama",
            "Ollama timeout after 300s",
        )
        findings = findings_for_preview(preview)
        assert findings["verdict"] == "unavailable"
        assert "did not run" in findings["summary"]
        assert "Ollama timeout" in findings["summary"]
        run = PromptRun(
            idea_id=idea.id,
            action_type="BUILD_AUDIT",
            status=PromptRunStatus.PENDING,
            triggered_by="auto-audit",
            job_type="ai",
        )
        db.session.add(run)
        db.session.commit()
        _audit_fail_open(
            idea,
            {"preview_id": str(preview.id)},
            str(run.id),
            "gemma3",
            "ollama",
            "timeout",
        )
        db.session.refresh(run)
        assert run.status == PromptRunStatus.FAILED


def test_build_review_context_cites_test_output_evidence(app):
    with app.app_context():
        inst = Instance(number=996, name="Review")
        db.session.add(inst)
        db.session.flush()
        idea = Idea(
            instance_id=inst.id,
            reference_code="IDEA-9960",
            prompt_title="Review",
            raw_content="Fix it",
        )
        db.session.add(idea)
        db.session.flush()
        db.session.add(
            SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="m",
                provider_used="ollama",
                result_data={
                    "summary": "done",
                    "written": True,
                    "files": [{"path": "app.py", "content": "print(1)"}],
                    "verification": {"state": "healthy", "message": "Booted."},
                },
                version=1,
                is_current=True,
                instance_id=inst.id,
            )
        )
        db.session.add(
            TestRun(
                idea_id=idea.id,
                status=TestRunStatus.COMPLETED,
                message="Completed — 1 passed, 1 failed, 0 skipped",
                output="smoke output tail: HTTP 500 on /api/items",
                triggered_by="auto-verify",
            )
        )
        row = __import__("app.models.idea_test", fromlist=["IdeaTest"]).IdeaTest(
            idea_id=idea.id,
            instance_id=inst.id,
            name="Contract: GET /api/items",
            status=TestStatus.FAILED,
            source="build",
            last_run_output="AssertionError: expected 200 got 500",
        )
        db.session.add(row)
        db.session.commit()
        text = build_review_context(idea)
        assert "Test output tail" in text
        assert "HTTP 500 on /api/items" in text
        assert "AssertionError: expected 200 got 500" in text
