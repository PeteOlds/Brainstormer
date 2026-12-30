"""BUILD_CODE: gates, targets CRUD, preview/write task flow."""

import json
import os
import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.extensions import db
from app.models import (
    Idea,
    Instance,
    InstanceBuildTarget,
    Membership,
    PromptConfig,
    PromptRun,
    SecondaryActionResult,
    User,
    UserRole,
)


def make_instance(number, name=None):
    instance = Instance(number=number, name=name or f"Inst {number}")
    db.session.add(instance)
    db.session.flush()
    return instance


def make_user(email, role=UserRole.USER):
    user = User(email=email, role=role)
    user.set_password("password123")
    db.session.add(user)
    db.session.flush()
    return user


def grant(user, instance, role):
    db.session.add(Membership(user_id=user.id, instance_id=instance.id, role=role))
    db.session.flush()


def login(client, email, instance_id=None):
    body = {"email": email, "password": "password123"}
    if instance_id:
        body["instance_id"] = str(instance_id)
    res = client.post("/api/v1/login", json=body)
    assert res.status_code == 200, res.get_json()
    return {"Authorization": f"Bearer {res.get_json()['data']['access_token']}"}


_seed_counter = [0]


def seed_idea(db, instance_id, email="build@t.test", status="SHIP"):
    from app.models import ROLE_INSTANCE_ADMIN

    _seed_counter[0] += 1
    admin = make_user(email)
    inst = db.session.get(Instance, instance_id)
    grant(admin, inst, ROLE_INSTANCE_ADMIN)
    prompt = PromptConfig(
        title="B",
        prompt_body="b",
        interval_minutes=60,
        model_name="llama3:8b",
        provider="ollama",
        is_active=True,
        created_by_id=admin.id,
        instance_id=inst.id,
    )
    db.session.add(prompt)
    db.session.flush()
    idea = Idea(
        reference_code=f"IDEA-B{_seed_counter[0]:04d}",
        prompt_title="B",
        raw_content="content",
        status=status,
        prompt_config_id=prompt.id,
        instance_id=inst.id,
    )
    db.session.add(idea)
    db.session.commit()
    return idea


def seed_design(idea, version=1, current=True):
    row = SecondaryActionResult(
        idea_id=idea.id,
        action_type="DESIGN_DOC",
        model_used="llama3:8b",
        provider_used="ollama",
        result_data={
            "architecture": "x" * 30,
            # REQ.144: the shared MANIFEST has no UI files, so the fixture
            # design explicitly opts out of screens (API-only product).
            "screens": "API only - no UI/screens; clients consume the JSON API.",
            "data_model": "z" * 30,
            "api_contracts": "w" * 30,
            "build_notes": "v" * 30,
            "open_questions": [],
        },
        version=version,
        is_current=current,
        instance_id=idea.instance_id,
    )
    db.session.add(row)
    db.session.commit()
    return row


def seed_target(instance_id, name="repo", path=None, admin_id=None):
    target = InstanceBuildTarget(
        instance_id=instance_id,
        name=name,
        path=path or "/tmp",
        created_by_id=admin_id,
    )
    db.session.add(target)
    db.session.commit()
    return target


MANIFEST = {
    "summary": "Minimal notes app slice with tests, all runnable locally.",
    "files": [
        {"path": "src/app.py", "content": "print('hello')\n"},
        {"path": "tests/test_app.py", "content": "def test_x():\n    assert True\n"},
    ],
}


class TestBuildGates:
    def test_build_requires_ship(self, app, client):
        with app.app_context():
            inst = make_instance(80, "BG")
            idea = seed_idea(db, inst.id, status="SCOPE")
            iid = inst.id
            idea_id = idea.id
        headers = login(client, "build@t.test", str(iid))
        res = client.post(
            f"/api/v1/ideas/{idea_id}/actions",
            json={"action_type": "BUILD_CODE", "confirm": True},
            headers=headers,
        )
        assert res.status_code == 400
        assert "Ship" in res.get_json()["message"]

    def test_build_requires_design_doc(self, app, client):
        with app.app_context():
            inst = make_instance(81, "BG2")
            idea = seed_idea(db, inst.id, email="build2@t.test")
            iid = inst.id
            idea_id = idea.id
        headers = login(client, "build2@t.test", str(iid))
        res = client.post(
            f"/api/v1/ideas/{idea_id}/actions",
            json={"action_type": "BUILD_CODE", "confirm": True},
            headers=headers,
        )
        assert res.status_code == 400
        assert "Design" in res.get_json()["message"]

    def test_build_requires_target(self, app, client, monkeypatch):
        # Ambient build roots differ between CI and local checkouts; force
        # none so this gate test does not auto-create a target repo.
        monkeypatch.setitem(app.config, "OPENCODE_BUILD_ROOTS", "")
        with app.app_context():
            inst = make_instance(82, "BG3")
            idea = seed_idea(db, inst.id, email="build3@t.test")
            seed_design(idea)
            iid = inst.id
            idea_id = idea.id
        headers = login(client, "build3@t.test", str(iid))
        res = client.post(
            f"/api/v1/ideas/{idea_id}/actions",
            json={"action_type": "BUILD_CODE", "confirm": True},
            headers=headers,
        )
        assert res.status_code == 400
        assert "No build repo selected" in res.get_json()["message"]


class TestBuildTargets:
    def test_crud_validation(self, app, client, tmp_path):
        from app.models import ROLE_INSTANCE_ADMIN

        with app.app_context():
            inst = make_instance(83, "BT")
            admin = make_user("bt@t.test")
            grant(admin, inst, ROLE_INSTANCE_ADMIN)
            db.session.commit()
            iid = inst.id
        headers = login(client, "bt@t.test", str(iid))

        # Missing name rejected.
        res = client.post(
            f"/api/v1/instances/{iid}/build-targets",
            json={"name": "", "path": str(tmp_path)},
            headers=headers,
        )
        assert res.status_code == 400

        # Outside roots / missing dir rejected (fail closed).
        res = client.post(
            f"/api/v1/instances/{iid}/build-targets",
            json={"name": "r", "path": "/definitely/not/here-xyz"},
            headers=headers,
        )
        assert res.status_code == 400

        # Valid root (tmp is outside default empty roots -> still 400
        # unless configured; here we only assert the shape, not success).
        res = client.get(f"/api/v1/instances/{iid}/build-targets", headers=headers)
        assert res.status_code == 200
        assert res.get_json()["data"]["targets"] == []

    def test_create_and_delete_with_roots(self, app, client, tmp_path):
        with app.app_context():
            from flask import current_app

            # Route reads flask config (base default is fail-closed "").
            current_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
            inst = make_instance(84, "BT2")
            admin = make_user("bt2@t.test")
            grant(admin, inst, "INSTANCE_ADMIN")
            db.session.commit()
            iid = inst.id
        headers = login(client, "bt2@t.test", str(iid))
        sub = tmp_path / "repo"
        sub.mkdir()
        res = client.post(
            f"/api/v1/instances/{iid}/build-targets",
            json={"name": "repo", "path": str(sub)},
            headers=headers,
        )
        assert res.status_code == 201, res.get_json()
        tid = res.get_json()["data"]["target"]["id"]
        # Duplicate name.
        res = client.post(
            f"/api/v1/instances/{iid}/build-targets",
            json={"name": "repo", "path": str(sub)},
            headers=headers,
        )
        assert res.status_code == 409
        # Delete.
        res = client.delete(
            f"/api/v1/instances/{iid}/build-targets/{tid}", headers=headers
        )
        assert res.status_code == 200


def _mock_manifest(monkeypatch=None):
    from app.services.llm_backends import GenerationResult

    return GenerationResult(text=json.dumps(MANIFEST), model="llama3:8b")


class TestBuildTargetResolution:
    """Which repo a BUILD_CODE run writes into."""

    def test_prefers_repo_named_after_idea(self, app, tmp_path):
        from app.routes.ideas import _resolve_build_target

        with app.app_context():
            inst = make_instance(74, "BR")
            idea = seed_idea(db, inst.id, email="br@t.test")
            other = seed_target(inst.id, name="IDEA-9603", path=str(tmp_path / "a"))
            own = seed_target(
                inst.id, name=idea.reference_code, path=str(tmp_path / "b")
            )
            db.session.commit()
            # The per-idea repo wins over the instance's other repo.
            assert _resolve_build_target(idea, None).id == own.id
            # An explicit choice is still honoured.
            assert _resolve_build_target(idea, str(other.id)).id == other.id

    def test_falls_back_to_only_repo(self, app, tmp_path):
        from app.routes.ideas import _resolve_build_target

        with app.app_context():
            inst = make_instance(75, "BR2")
            idea = seed_idea(db, inst.id, email="br2@t.test")
            only = seed_target(inst.id, name="shared", path=str(tmp_path / "c"))
            db.session.commit()
            assert _resolve_build_target(idea, None).id == only.id

    def test_child_uses_the_parent_repo(self, app, tmp_path):
        from app.services.build_targets import resolve_build_target

        with app.app_context():
            inst = make_instance(76, "BR3")
            parent = seed_idea(db, inst.id, email="br3p@t.test", status="SCALE")
            child = Idea(
                reference_code="IDEA-BR3C",
                prompt_title="Child",
                raw_content="fix it",
                status="SPARK",
                instance_id=inst.id,
                parent_id=parent.id,
            )
            db.session.add(child)
            db.session.commit()
            parent_target = seed_target(
                inst.id, name=parent.reference_code, path=str(tmp_path)
            )
            other_dir = tmp_path / "other"
            other_dir.mkdir()
            seed_target(inst.id, name="another-app", path=str(other_dir))

            target, reason = resolve_build_target(child)
            assert reason is None
            assert target.id == parent_target.id

    def test_standalone_idea_gets_a_repo_named_after_it(self, app, tmp_path):
        from app.services.build_targets import resolve_build_target

        with app.app_context():
            from flask import current_app

            current_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
            inst = make_instance(77, "BR4")
            idea = seed_idea(db, inst.id, email="br4@t.test")

            target, reason = resolve_build_target(idea, allow_create=True)
            assert reason is None
            assert target.name == idea.reference_code
            assert target.path == os.path.realpath(tmp_path / idea.reference_code)
            assert os.path.isdir(target.path)

            again, _ = resolve_build_target(idea, allow_create=True)
            assert again.id == target.id

    def test_child_auto_create_uses_the_parent_repo(self, app, tmp_path):
        from app.services.build_targets import resolve_build_target

        with app.app_context():
            from flask import current_app

            current_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
            inst = make_instance(78, "BR5")
            parent = seed_idea(db, inst.id, email="br5p@t.test", status="SCALE")
            child = Idea(
                reference_code="IDEA-BR5C",
                prompt_title="Child",
                raw_content="fix it",
                status="SPARK",
                instance_id=inst.id,
                parent_id=parent.id,
            )
            db.session.add(child)
            db.session.commit()

            target, reason = resolve_build_target(child, allow_create=True)
            assert reason is None
            assert target.name == parent.reference_code
            assert os.path.isdir(target.path)


class TestBuildTask:
    def test_preview_saves_manifest_unwritten(self, celery_app, tmp_path):
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(85, "BP")
            idea = seed_idea(db, inst.id, email="bp@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.return_value = {
                    "response": json.dumps(MANIFEST)
                }
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "build_stage": 2},
                    run_id=str(rid),
                )
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            ).one()
            assert row.version == 1 and row.is_current is True
            assert row.result_data["written"] is False
            assert row.result_data["build_stage"] == 2
            paths = [f["path"] for f in row.result_data["files"]]
            assert paths == [
                "src/app.py",
                "tests/test_app.py",
                "AGENTS.md",
                ".gitignore",
                "opencode.json",
                ".opencode/agent/reviewer.md",
                ".opencode/agent/explorer.md",
            ]
            agents = next(
                f for f in row.result_data["files"] if f["path"] == "AGENTS.md"
            )
            assert "# AGENTS.md" in agents["content"]
            assert "src/app.py" in agents["content"]
            assert row.target_id is not None and row.target_name == "repo"
            assert row.result_data.get("target_path") == str(tmp_path)
            db.session.expire_all()
            assert db.session.get(PromptRun, rid).status.value == "SUCCESS"
            # Nothing written yet.
            assert not (tmp_path / "src" / "app.py").exists()

    def test_preview_retries_once_when_lint_rejects(self, celery_app, tmp_path):
        """BUG.110: a manifest rejected by deterministic lint (TODO marker)
        is regenerated once with the problems fed back, not failed."""
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(87, "BLR")
            idea = seed_idea(db, inst.id, email="blr@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            bad = {
                "summary": MANIFEST["summary"],
                "files": [
                    {"path": "src/app.py", "content": "# TODO: implement later\n"},
                    MANIFEST["files"][1],
                ],
            }
            prompts_seen = []

            def fake_generate(**kwargs):
                prompts_seen.append(kwargs.get("prompt") or "")
                payload = bad if len(prompts_seen) == 1 else MANIFEST
                return {"response": json.dumps(payload)}

            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.side_effect = fake_generate
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "build_stage": 1},
                    run_id=str(rid),
                )
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            ).one()
            assert row.is_current is True
            app_py = next(
                f for f in row.result_data["files"] if f["path"] == "src/app.py"
            )
            assert "TODO" not in app_py["content"]
            assert len(prompts_seen) == 2
            assert "rejected by deterministic checks" in prompts_seen[1]
            db.session.expire_all()
            assert db.session.get(PromptRun, rid).status.value == "SUCCESS"

    def test_preview_retries_undefined_name(self, celery_app, tmp_path):
        """REQ.144 (IDEA-3638): an undefined name is a lint problem with
        the exact file/line fed back into the regeneration prompt."""
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(105, "BUN")
            idea = seed_idea(db, inst.id, email="bun@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            bad = {
                "summary": MANIFEST["summary"],
                "files": [
                    {
                        "path": "src/app.py",
                        "content": (
                            "from flask import Flask\n"
                            "app = Flask(__name__)\n"
                            "name = secure_filename('x')\n"
                        ),
                    },
                    MANIFEST["files"][1],
                ],
            }
            prompts_seen = []

            def fake_generate(**kwargs):
                prompts_seen.append(kwargs.get("prompt") or "")
                payload = bad if len(prompts_seen) == 1 else MANIFEST
                return {"response": json.dumps(payload)}

            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.side_effect = fake_generate
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "build_stage": 1},
                    run_id=str(rid),
                )
            assert len(prompts_seen) == 2
            assert "undefined name 'secure_filename'" in prompts_seen[1]
            assert "src/app.py:3" in prompts_seen[1]
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            ).one()
            assert row.is_current is True
            db.session.expire_all()
            assert db.session.get(PromptRun, rid).status.value == "SUCCESS"

    def test_preview_retries_missing_ui_for_screen_design(self, celery_app, tmp_path):
        """REQ.144: a Design with screens must produce UI files; the gap
        is fed back and a manifest with a template passes."""
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(106, "BUI")
            idea = seed_idea(db, inst.id, email="bui@t.test")
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type="DESIGN_DOC",
                    model_used="test",
                    provider_used="ollama",
                    result_data={
                        "architecture": "x" * 30,
                        "screens": "Home list and detail.",
                        "data_model": "z" * 30,
                        "api_contracts": "w" * 30,
                        "build_notes": "v" * 30,
                        "open_questions": [],
                        "screen_specs": [{"name": "Home", "purpose": "List ideas"}],
                    },
                    version=1,
                    is_current=True,
                    instance_id=idea.instance_id,
                )
            )
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            with_ui = {
                **MANIFEST,
                "files": [
                    {
                        "path": "src/app.py",
                        "content": (
                            "from flask import Flask, render_template\n"
                            "app = Flask(__name__)\n"
                            "@app.route('/')\n"
                            "def home():\n"
                            "    return render_template('index.html')\n"
                        ),
                    },
                    MANIFEST["files"][1],
                    {
                        "path": "templates/index.html",
                        "content": "<h1>Ideas</h1>\n",
                    },
                ],
            }
            prompts_seen = []

            def fake_generate(**kwargs):
                prompts_seen.append(kwargs.get("prompt") or "")
                payload = MANIFEST if len(prompts_seen) == 1 else with_ui
                return {"response": json.dumps(payload)}

            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.side_effect = fake_generate
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "build_stage": 1},
                    run_id=str(rid),
                )
            assert len(prompts_seen) == 2
            assert "no UI files" in prompts_seen[1]
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            ).one()
            paths = [f["path"] for f in row.result_data["files"]]
            assert "templates/index.html" in paths
            db.session.expire_all()
            assert db.session.get(PromptRun, rid).status.value == "SUCCESS"

    def test_confirm_rejects_missing_ui_for_screen_design(self, celery_app, tmp_path):
        """REQ.144: confirm-write applies the same completeness lint, so a
        legacy screen-design preview with no UI cannot be written."""
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(107, "BCUI")
            idea = seed_idea(db, inst.id, email="bcui@t.test")
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type="DESIGN_DOC",
                    model_used="test",
                    provider_used="ollama",
                    result_data={
                        "architecture": "x" * 30,
                        "screens": "Home list and detail.",
                        "data_model": "z" * 30,
                        "api_contracts": "w" * 30,
                        "build_notes": "v" * 30,
                        "open_questions": [],
                        "screen_specs": [{"name": "Home", "purpose": "List ideas"}],
                    },
                    version=1,
                    is_current=True,
                    instance_id=idea.instance_id,
                )
            )
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type="BUILD_CODE",
                    model_used="test",
                    provider_used="ollama",
                    result_data={**MANIFEST, "written": False},
                    version=1,
                    is_current=True,
                    target_id=str(tid),
                    target_name=target.name,
                    instance_id=idea.instance_id,
                )
            )
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            from app.tasks.ollama_tasks import run_secondary_action

            run_secondary_action(
                str(idea_id),
                "BUILD_CODE",
                extra_context={"target_id": str(tid), "confirm_build": True},
                run_id=str(rid),
            )
            db.session.expire_all()
            failed = db.session.get(PromptRun, rid)
            assert failed.status.value == "FAILED"
            assert "no UI files" in (failed.error or "")
            assert not (tmp_path / "src" / "app.py").exists()

    def test_preview_auto_adds_missing_import_requirement(self, celery_app, tmp_path):
        """BUG.115 slice 1: flask_cors imported but not in requirements —
        the preview gains Flask-Cors instead of failing at boot."""
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(88, "BIA")
            idea = seed_idea(db, inst.id, email="bia@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            manifest = {
                "summary": "App importing flask_cors.",
                "files": [
                    {
                        "path": "src/app.py",
                        "content": "from flask_cors import CORS\nprint('hi')\n",
                    },
                    {"path": "requirements.txt", "content": "Flask==3.0\n"},
                    MANIFEST["files"][1],
                ],
            }

            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.return_value = {
                    "response": json.dumps(manifest)
                }
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "build_stage": 1},
                    run_id=str(rid),
                )
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            ).one()
            req = next(
                f for f in row.result_data["files"] if f["path"] == "requirements.txt"
            )
            assert "Flask-Cors" in req["content"]
            warnings = row.result_data.get("dependency_warnings") or []
            assert any("Flask-Cors" in w for w in warnings)
            db.session.expire_all()
            assert db.session.get(PromptRun, rid).status.value == "SUCCESS"

    def test_preview_retries_twice_when_lint_rejects_twice(self, celery_app, tmp_path):
        """BUG.118: two lint rejections then a clean manifest succeeds;
        retry prompts name the offending lines."""
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(89, "BL2")
            idea = seed_idea(db, inst.id, email="bl2@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            bad = {
                "summary": MANIFEST["summary"],
                "files": [
                    {"path": "src/app.py", "content": "# TODO: later\n"},
                    MANIFEST["files"][1],
                ],
            }
            prompts_seen = []

            def fake_generate(**kwargs):
                prompts_seen.append(kwargs.get("prompt") or "")
                payload = bad if len(prompts_seen) < 3 else MANIFEST
                return {"response": json.dumps(payload)}

            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.side_effect = fake_generate
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "build_stage": 1},
                    run_id=str(rid),
                )
            assert len(prompts_seen) == 3
            assert "src/app.py:1" in prompts_seen[1]
            assert "second rejection" in prompts_seen[2]
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            ).one()
            assert row.is_current is True
            db.session.expire_all()
            assert db.session.get(PromptRun, rid).status.value == "SUCCESS"

    def test_preview_repairs_sqlalchemy_config_key(self, celery_app, tmp_path):
        """BUG.120: wrong DATABASE_URL config key is rewritten at preview."""
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(91, "BRC")
            idea = seed_idea(db, inst.id, email="brc@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id
            manifest = {
                "summary": "App with the classic config-key mistake.",
                "files": [
                    {
                        "path": "src/app.py",
                        "content": (
                            "from flask import Flask\n"
                            "app = Flask(__name__)\n"
                            "app.config['DATABASE_URL'] = 'sqlite:///app.db'\n"
                        ),
                    },
                    {"path": "requirements.txt", "content": "Flask==3.0\n"},
                ],
            }
            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.return_value = {
                    "response": json.dumps(manifest)
                }
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "build_stage": 1},
                    run_id=str(rid),
                )
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            ).one()
            app_py = next(
                f for f in row.result_data["files"] if f["path"] == "src/app.py"
            )
            assert "SQLALCHEMY_DATABASE_URI" in app_py["content"]
            assert "config['DATABASE_URL']" not in app_py["content"]

    def test_confirm_writes_files_new_version(self, celery_app, tmp_path):
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(86, "BC")
            idea = seed_idea(db, inst.id, email="bc@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id

            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.return_value = {
                    "response": json.dumps(MANIFEST)
                }
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid)},
                )
                # Confirm path must not call the LLM again.
                mock_cls.return_value.generate_sync.reset_mock()
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "confirm_build": True},
                )
                mock_cls.return_value.generate_sync.assert_not_called()
            assert (tmp_path / "src" / "app.py").read_text() == "print('hello')\n"
            rows = (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea_id, action_type="BUILD_CODE"
                )
                .order_by(SecondaryActionResult.version)
                .all()
            )
            assert [r.version for r in rows] == [1, 2]
            assert rows[1].result_data["written"] is True
            assert rows[1].result_data["write_report"]
            assert rows[1].result_data.get("target_path") == str(tmp_path)

    def test_confirm_queues_release_review(self, celery_app, tmp_path):
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        celery_app.config["AUTO_BUILD_REVIEW"] = True
        with celery_app.app_context():
            inst = make_instance(87, "BR")
            idea = seed_idea(db, inst.id, email="br@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.return_value = {
                    "response": json.dumps(MANIFEST)
                }
                run_secondary_action(
                    str(idea_id), "BUILD_CODE", extra_context={"target_id": str(tid)}
                )
                with patch("app.services.idea_helpers._enqueue_action") as enqueue:
                    run_secondary_action(
                        str(idea_id),
                        "BUILD_CODE",
                        extra_context={"target_id": str(tid), "confirm_build": True},
                    )
            enqueue.assert_called_once()
            assert enqueue.call_args.args[1] == "BUILD_REVIEW"
            assert enqueue.call_args.kwargs["triggered_by"] == "auto"

    def test_confirm_refuses_unrunnable_manifest(self, celery_app, tmp_path):
        """No entry point -> fail before writing, so Built means runnable."""
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        manifest = {
            "summary": "Notes about the build with no runnable entry point.",
            "files": [{"path": "README.md", "content": "hi\n"}],
        }
        with celery_app.app_context():
            inst = make_instance(73, "BU")
            idea = seed_idea(db, inst.id, email="bu@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            from app.tasks.ollama_tasks import run_secondary_action

            with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
                mock_cls.return_value.generate_sync.return_value = {
                    "response": json.dumps(manifest)
                }
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid)},
                    run_id=str(rid),
                )
            db.session.expire_all()
            failed = db.session.get(PromptRun, rid)
            assert failed.status.value == "FAILED"
            # BUG.128: the precise reason arrives at preview time now,
            # fed into the lint-retry loop (including the entry-point hint).
            assert "runnable entry point" in (failed.error or "")
            # Nothing was written, and no version claims to be Built.
            assert not (tmp_path / "README.md").exists()
            rows = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            ).all()
            assert all(not r.result_data["written"] for r in rows)

    def test_confirm_without_preview_fails(self, celery_app, tmp_path):
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(87, "BN")
            idea = seed_idea(db, inst.id, email="bn@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            tid, idea_id = target.id, idea.id
            run = PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            rid = run.id

            from app.tasks.ollama_tasks import run_secondary_action

            run_secondary_action(
                str(idea_id),
                "BUILD_CODE",
                extra_context={"target_id": str(tid), "confirm_build": True},
                run_id=str(rid),
            )
            db.session.expire_all()
            assert db.session.get(PromptRun, rid).status.value == "FAILED"


class TestBuildSchema:
    def test_unsafe_paths_rejected(self):
        from pydantic import ValidationError

        from app.schemas.ollama_schemas import BuildCodeOutput

        summary = "A proper summary of what was built here ok."
        for bad in [
            "/abs/path.py",
            "../escape.py",
            "a/../../b.py",
            "",
            "x" * 201,
            "~/x.py",
            "C:/x.py",
        ]:
            with pytest.raises(ValidationError):
                BuildCodeOutput(summary=summary, files=[{"path": bad, "content": "x"}])

    def test_caps_enforced(self):
        from pydantic import ValidationError

        from app.schemas.ollama_schemas import BuildCodeOutput

        big = "x" * 15001
        try:
            BuildCodeOutput(
                summary="A proper summary of what was built here ok.",
                files=[{"path": "a.py", "content": big}],
            )
        except ValidationError:
            pass
        else:
            raise AssertionError("oversize file accepted")

    def test_traversal_write_refused(self, tmp_path):
        from app.services.build_service import BuildError, join_target_path

        try:
            join_target_path(str(tmp_path), "../escape.py")
        except BuildError:
            pass
        else:
            raise AssertionError("traversal accepted")
        assert join_target_path(str(tmp_path), "src/a.py") == str(
            tmp_path / "src" / "a.py"
        )


class TestTargetDefaults:
    def test_config_default_root_is_repo_projects(self, app):
        with app.app_context():
            from flask import current_app

            roots = current_app.config["OPENCODE_BUILD_ROOTS"]
            assert roots.endswith(os.path.join("", "projects")) or "projects" in roots

    def test_create_auto_creates_missing_dir(self, app, client, tmp_path):
        import os as _os

        with app.app_context():
            from flask import current_app

            current_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
            inst = make_instance(88, "BD")
            admin = make_user("bd@t.test")
            grant(admin, inst, "INSTANCE_ADMIN")
            db.session.commit()
            iid = inst.id
        headers = login(client, "bd@t.test", str(iid))
        new_dir = tmp_path / "auto" / "nested"
        assert not new_dir.exists()
        res = client.post(
            f"/api/v1/instances/{iid}/build-targets",
            json={"name": "auto", "path": str(new_dir)},
            headers=headers,
        )
        assert res.status_code == 201, res.get_json()
        assert new_dir.is_dir()

    def test_create_hands_new_dir_to_parent_owner(
        self, app, client, tmp_path, monkeypatch
    ):
        import os as _os

        with app.app_context():
            from flask import current_app

            current_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
            inst = make_instance(90, "BH")
            admin = make_user("bh@t.test")
            grant(admin, inst, "INSTANCE_ADMIN")
            db.session.commit()
            iid = inst.id
        headers = login(client, "bh@t.test", str(iid))
        calls = []
        real_chown = _os.chown

        def _spy(path, uid, gid, *a, **k):
            calls.append((str(path), uid, gid))
            return real_chown(path, uid, gid, *a, **k)

        monkeypatch.setattr(_os, "chown", _spy)
        new_dir = tmp_path / "owned" / "repo"
        res = client.post(
            f"/api/v1/instances/{iid}/build-targets",
            json={"name": "owned", "path": str(new_dir)},
            headers=headers,
        )
        assert res.status_code == 201, res.get_json()
        parent = _os.stat(tmp_path)
        # Both created levels (not just the leaf) inherit the owner.
        assert calls == [
            (str(new_dir), parent.st_uid, parent.st_gid),
            (str(tmp_path / "owned"), parent.st_uid, parent.st_gid),
        ]

    def test_create_outside_roots_still_refused(self, app, client, tmp_path):
        with app.app_context():
            from flask import current_app

            current_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
            inst = make_instance(89, "BE")
            admin = make_user("be@t.test")
            grant(admin, inst, "INSTANCE_ADMIN")
            db.session.commit()
            iid = inst.id
        headers = login(client, "be@t.test", str(iid))
        res = client.post(
            f"/api/v1/instances/{iid}/build-targets",
            json={"name": "evil", "path": "/tmp/evil-root-xyz"},
            headers=headers,
        )
        assert res.status_code == 400

    def test_list_includes_defaults(self, app, client):
        with app.app_context():
            inst = make_instance(90, "BF")
            admin = make_user("bf@t.test")
            grant(admin, inst, "INSTANCE_ADMIN")
            db.session.commit()
            iid = inst.id
        headers = login(client, "bf@t.test", str(iid))
        res = client.get(f"/api/v1/instances/{iid}/build-targets", headers=headers)
        assert res.status_code == 200
        assert "defaults" in res.get_json()["data"]

    def test_defaults_include_configured_root(self, app, client, tmp_path):
        from app.models import SystemSettings

        with app.app_context():
            from flask import current_app

            current_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
            inst = make_instance(91, "BG")
            admin = make_user("bg@t.test")
            grant(admin, inst, "INSTANCE_ADMIN")
            db.session.add(
                SystemSettings(
                    instance_id=inst.id, builds={"default_root": str(tmp_path)}
                )
            )
            db.session.commit()
            iid = inst.id
        headers = login(client, "bg@t.test", str(iid))
        res = client.get(f"/api/v1/instances/{iid}/build-targets", headers=headers)
        assert res.status_code == 200
        assert res.get_json()["data"]["defaults"]["configured_root"] == str(tmp_path)


class TestBuildRuntimeInfo:
    def test_extract_from_dockerfile_and_compose(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [
                {
                    "path": "Dockerfile",
                    "content": 'FROM python:3.12\nEXPOSE 8000\nCMD ["python", "-m", "uvicorn", "src.main:app"]\n',
                },
                {
                    "path": "docker-compose.yml",
                    "content": 'services:\n  api:\n    ports: ["3000:8000"]\n',
                },
                {
                    "path": ".env.example",
                    "content": "#x\nADMIN_USER=admin\nADMIN_PASSWORD=secret\n",
                },
            ]
        )
        assert info["port"] == 3000
        assert "uvicorn" in (info["start_command"] or "")
        from app.tasks.ollama_tasks import _host_network_ip

        assert info["app_url"] == f"http://{_host_network_ip()}:3000"
        assert info["frontend_url"] is None
        assert info["credentials"] == {
            "ADMIN_USER": "<set via environment>",
            "ADMIN_PASSWORD": "<set via environment>",
        }
        assert info["run_notes"]
        # The How-to-run panel already shows the command as a copyable Run
        # row — the notes must not restate it.
        assert "Start command:" not in (info["run_notes"] or "")

    def test_healthcheck_cmd_does_not_mask_the_start_command(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [
                {
                    "path": "backend/Dockerfile",
                    "content": (
                        "FROM python:3.12\n"
                        "HEALTHCHECK --interval=10s \\\n"
                        "    CMD python -c \"print('ok')\"\n"
                        'CMD ["gunicorn", "--bind", "0.0.0.0:8000", "app:app"]\n'
                    ),
                },
                {"path": "backend/src/app.py", "content": "app = 1\n"},
            ]
        )
        assert "gunicorn" in (info["start_command"] or "")
        assert "print" not in (info["start_command"] or "")

    def test_extract_frontend_service_url(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [
                {
                    "path": "docker-compose.yml",
                    "content": (
                        "services:\n"
                        "  backend:\n"
                        "    ports: ['8001:8000']\n"
                        "  frontend:\n"
                        "    image: nginx:alpine\n"
                        '    ports: ["3000:3000"]\n'
                    ),
                },
            ]
        )
        # Backend keeps the API port; the human UI gets its own URL.
        assert info["port"] == 8001
        from app.tasks.ollama_tasks import _host_network_ip

        assert info["app_url"] == f"http://{_host_network_ip()}:8001"
        assert info["frontend_port"] == 3000
        from app.tasks.ollama_tasks import _host_network_ip

        assert info["frontend_url"] == f"http://{_host_network_ip()}:3000"
        # The browser line names the UI, never the raw API.
        from app.tasks.ollama_tasks import _host_network_ip

        assert f"http://{_host_network_ip()}:3000" in (info["run_notes"] or "")
        assert "Open http://localhost:8001" not in (info["run_notes"] or "")

    def test_extract_empty_manifest(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info([{"path": "README.md", "content": "hi"}])
        assert info["port"] is None
        assert info["start_command"] is None
        assert info["run_notes"] is None

    def test_infers_flask_entry_without_dockerfile(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [
                {
                    "path": "app.py",
                    "content": "from flask import Flask\napp = Flask(__name__)\n",
                },
                {"path": "templates/index.html", "content": "<h1>hi</h1>"},
            ]
        )
        assert info["start_command"] == (
            "python3 -m flask --app app run --host 0.0.0.0 --port 5000"
        )
        assert info["port"] == 5000
        assert info["app_url"].endswith(":5000")
        assert "inferred from app.py" in (info["run_notes"] or "")
        # No requirements.txt shipped: say so instead of failing at start.
        assert "install flask" in (info["run_notes"] or "")

    def test_infers_fastapi_entry_under_src(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [
                {
                    "path": "src/main.py",
                    "content": "from fastapi import FastAPI\napp = FastAPI()\n",
                },
                {"path": "requirements.txt", "content": "fastapi\nuvicorn\n"},
            ]
        )
        assert info["start_command"] == (
            "python3 -m uvicorn src.main:app --host 0.0.0.0 --port 8000"
        )
        assert info["port"] == 8000

    def test_infers_plain_script_entry(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [{"path": "src/app.py", "content": "print('hello')\n"}]
        )
        assert info["start_command"] == "python3 src/app.py"
        assert info["port"] is None

    def test_system_dependency_note(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [{"path": "requirements.txt", "content": "pytesseract==0.3.10\n"}]
        )
        assert "tesseract-ocr" in (info["run_notes"] or "")

    def test_primary_dockerfile_prefers_changed_service(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [
                {
                    "path": "backend/Dockerfile",
                    "content": 'FROM python:3.12\nEXPOSE 8000\nCMD ["python", "app.py"]\n',
                },
                {"path": "backend/src/app.py", "content": "print('hi')\n"},
                {
                    "path": "frontend/Dockerfile",
                    "content": 'FROM node:20\nCMD ["npm", "start"]\n',
                },
                {
                    "path": "frontend/package.json",
                    "content": '{"scripts":{"start":"react-scripts start"}}\n',
                },
                {
                    "path": "docker-compose.yml",
                    "content": (
                        "services:\n  backend:\n    build: ./backend\n"
                        "    ports: ['8000:8000']\n  frontend:\n    build: ./frontend\n"
                        "    ports: ['3000:3000']\n"
                    ),
                },
            ],
            preferred_paths=["backend/src/app.py"],
        )
        assert info["start_dir"] == "backend"
        assert info["port"] == 8000
        assert "python" in (info["start_command"] or "")

    def test_dockerfile_cmd_wins_over_inference(self):
        from app.tasks.ollama_tasks import _extract_runtime_info

        info = _extract_runtime_info(
            [
                {
                    "path": "Dockerfile",
                    "content": 'FROM x\nCMD ["node", "server.js"]\n',
                },
                {
                    "path": "app.py",
                    "content": "from flask import Flask\napp = Flask(__name__)\n",
                },
            ]
        )
        assert info["start_command"] == '["node", "server.js"]'


def _hold_port():
    """Bind+listen an ephemeral port; returns (socket, port)."""
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    return sock, sock.getsockname()[1]


class TestBuildPortAllocation:
    def test_port_in_use(self):
        from app.services.build_service import port_in_use

        sock, busy = _hold_port()
        try:
            assert port_in_use(busy) is True
        finally:
            sock.close()
        assert port_in_use(0) is False
        assert port_in_use("not-a-port") is False

    def test_time_wait_after_clean_stop_reads_free(self):
        """A just-stopped server leaves TIME_WAIT sockets; a restart must
        not read those as busy (the failure seen live after stopping the
        8001 app). Server-side close puts our side in TIME_WAIT."""
        import socket as _socket
        import time as _time

        from app.services.build_service import port_in_use

        srv = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        srv.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        cli = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        try:
            cli.connect(("127.0.0.1", port))
            conn, _ = srv.accept()
            conn.close()  # server closes first -> our TIME_WAIT
            _time.sleep(0.2)
            srv.close()  # listener gone: only TIME_WAIT remains
            assert port_in_use(port) is False
        finally:
            cli.close()
            srv.close()

    def test_allocate_port_skips_busy(self):
        from app.services.build_service import allocate_port, port_in_use

        sock, busy = _hold_port()
        try:
            port, changed = allocate_port(busy)
            assert changed is True
            assert port != busy
            assert port_in_use(port) is False
        finally:
            sock.close()

    def test_rewrite_source_port(self):
        from app.tasks.ollama_tasks import _rewrite_source_port

        files = [
            {
                "path": "backend/src/app.py",
                "content": "app.run(host='0.0.0.0', port=8000)\n",
            }
        ]
        out, count = _rewrite_source_port(files, 8000, 8001)
        assert count == 1
        assert "port=8001" in out[0]["content"]

    def test_allocate_build_port_avoid_moves_even_when_port_free(self, monkeypatch):
        import app.services.build_service as bs
        from app.tasks.ollama_tasks import _allocate_build_port, _host_network_ip

        monkeypatch.setattr(bs, "port_in_use", lambda p: False)
        runtime = {
            "port": 5000,
            "app_url": f"http://{_host_network_ip()}:5000",
            "start_command": "python3 -m flask --app src.app run --host 0.0.0.0 --port 5000",
        }
        files = [
            {"path": "src/app.py", "content": "app.run(host='0.0.0.0', port=5000)\n"},
        ]
        out, new_files, report = _allocate_build_port(runtime, files, avoid={5000})
        assert out["port"] == 5001
        assert out["port_requested"] == 5000
        assert out["port_changed"] is True
        assert out["app_url"] == f"http://{_host_network_ip()}:5001"
        assert "--port 5001" in out["start_command"]
        assert "port=5001" in new_files[0]["content"]
        assert any("assigned to another app" in line for line in report)
        assert "assigned to another app" in out["run_notes"]

    def test_allocate_port_skips_avoided_ports(self, monkeypatch):
        import app.services.build_service as bs

        monkeypatch.setattr(bs, "port_in_use", lambda p: False)
        port, changed = bs.allocate_port(5000, avoid={5000, 5001})
        assert (port, changed) == (5002, True)

    def test_allocate_build_port_free_keeps_values(self):
        import socket

        from app.tasks.ollama_tasks import _allocate_build_port

        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        free = probe.getsockname()[1]
        probe.close()
        runtime = {"port": free, "app_url": f"http://localhost:{free}"}
        out, files, report = _allocate_build_port(runtime, [])
        assert out["port"] == free
        assert out.get("port_changed") is not True
        assert report == []

    def test_allocate_build_port_rewrites_host_side(self):
        from app.tasks.ollama_tasks import _allocate_build_port, _host_network_ip

        sock, busy = _hold_port()
        try:
            runtime = {
                "port": busy,
                "app_url": f"http://{_host_network_ip()}:{busy}",
                "start_command": '["python", "-m", "uvicorn", "src.main:app", '
                f'"--host", "0.0.0.0", "--port", "{busy}"]',
                "run_notes": f"Open http://localhost:{busy} in your browser once it is running.",
            }
            files = [
                {
                    "path": "docker-compose.yml",
                    "content": (
                        "services:\n  web:\n    image: demo\n"
                        f'    ports: ["{busy}:8000"]\n'
                    ),
                }
            ]
            out, new_files, report = _allocate_build_port(runtime, files)
            new = out["port"]
            assert new != busy
            assert out["port_requested"] == busy
            assert out["port_changed"] is True
            assert out["app_url"] == f"http://{_host_network_ip()}:{new}"
            assert f'"{new}"]' in out["start_command"]
            assert f'"{busy}"]' not in out["start_command"]
            assert f"http://{_host_network_ip()}:{new}" in out["run_notes"]
            assert f"http://{_host_network_ip()}:{busy}" not in out["run_notes"]
            assert f"{new}:8000" in new_files[0]["content"]
            assert f"{busy}:8000" not in new_files[0]["content"]
            # Plain language for non-technical users, on the row and report.
            assert "already in use" in out["run_notes"]
            assert any("already in use" in line for line in report)
        finally:
            sock.close()

    def test_allocate_frontend_port_moves_dashboard(self):
        import socket

        from app.tasks.ollama_tasks import _allocate_build_port

        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        free_api = probe.getsockname()[1]
        probe.close()
        from app.tasks.ollama_tasks import _host_network_ip

        sock, busy = _hold_port()
        try:
            runtime = {
                "port": free_api,
                "app_url": f"http://{_host_network_ip()}:{free_api}",
                "frontend_port": busy,
                "frontend_url": f"http://{_host_network_ip()}:{busy}",
                "run_notes": f"Open http://localhost:{busy} in your browser once it is running.",
            }
            files = [
                {
                    "path": "docker-compose.yml",
                    "content": (
                        "services:\n  backend:\n    ports: "
                        f'["{free_api}:8000"]\n  frontend:\n    ports: ["{busy}:3000"]\n'
                    ),
                }
            ]
            out, new_files, report = _allocate_build_port(runtime, files)
            new = out["frontend_port"]
            assert new != busy
            assert out["frontend_url"] == f"http://{_host_network_ip()}:{new}"
            # Backend untouched.
            assert out["port"] == free_api
            assert f"{new}:3000" in new_files[0]["content"]
            assert f"{busy}:3000" not in new_files[0]["content"]
            assert f"http://{_host_network_ip()}:{new}" in out["run_notes"]
            assert any("Dashboard port" in line for line in report)
        finally:
            sock.close()


class TestServerPath:
    def test_translates_container_root_to_host(self, tmp_path, monkeypatch):
        import os as _os

        from app.services import build_service as bs

        monkeypatch.setenv("OPENCODE_BUILD_ROOTS", f"/app/projects{_os.pathsep}/builds")
        monkeypatch.setenv(
            "OPENCODE_SERVER_BUILD_ROOTS",
            f"/mnt/host/projects{_os.pathsep}/mnt/host/builds",
        )
        assert bs.server_path("/app/projects/IDEA-1") == "/mnt/host/projects/IDEA-1"
        assert bs.server_path("/builds/x") == "/mnt/host/builds/x"

    def test_unmapped_paths_pass_through(self, tmp_path, monkeypatch):
        import os as _os

        from app.services import build_service as bs

        monkeypatch.setenv("OPENCODE_BUILD_ROOTS", "/app")
        monkeypatch.delenv("OPENCODE_SERVER_BUILD_ROOTS", raising=False)
        assert bs.server_path("/app/x") == "/app/x"
        assert bs.server_path("") == ""
        # Shorter server list: extras stay untranslated, never raise.
        monkeypatch.setenv("OPENCODE_SERVER_BUILD_ROOTS", "/mnt/host/a")
        monkeypatch.setenv("OPENCODE_BUILD_ROOTS", f"/app{_os.pathsep}/builds")
        assert bs.server_path("/builds/x") == "/builds/x"

    def test_container_path_inverts_server_path(self, tmp_path, monkeypatch):
        import os as _os

        from app.services import build_service as bs

        monkeypatch.setenv("OPENCODE_BUILD_ROOTS", f"/app/projects{_os.pathsep}/builds")
        monkeypatch.setenv(
            "OPENCODE_SERVER_BUILD_ROOTS",
            f"/mnt/host/projects{_os.pathsep}/mnt/host/builds",
        )
        assert (
            bs.container_path("/mnt/host/projects/IDEA-1/backend")
            == "/app/projects/IDEA-1/backend"
        )
        assert bs.container_path("/mnt/host/builds/x") == "/builds/x"
        assert bs.container_path("/elsewhere/x") == "/elsewhere/x"
        assert bs.container_path("") == ""


class TestDeriveRunbook:
    _FILES = [
        {"path": "backend/src/main.py", "content": "x"},
        {"path": "backend/src/config.py", "content": "x"},
        {"path": "backend/requirements.txt", "content": "fastapi\n"},
        {"path": "docker-compose.yml", "content": "x"},
    ]

    def test_gunicorn_flags_before_app_resolve_app_dir(self):
        from app.tasks.ollama_tasks import _derive_runbook

        rb = _derive_runbook(
            self._FILES,
            '["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", '
            '"--access-logfile", "-", "src.main:app"]',
            "/mnt/host/IDEA-1",
        )
        assert rb is not None
        assert rb["workdir"] == "/mnt/host/IDEA-1/backend"
        assert "gunicorn" in rb["run"]
        assert "src.main:app" in rb["run"]

    def test_uvicorn_module_resolves_app_dir(self):
        from app.tasks.ollama_tasks import _derive_runbook

        rb = _derive_runbook(
            self._FILES,
            '["python", "-m", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8001"]',
            "/mnt/host/IDEA-1",
        )
        assert rb is not None
        assert rb["workdir"] == "/mnt/host/IDEA-1/backend"
        # Display strings use their own venv so pasting them on the host
        # cannot replace the supervised `.venv` with a foreign interpreter.
        assert rb["setup"] == (
            'cd "/mnt/host/IDEA-1/backend" && rm -rf .venv-local && '
            "python3 -m venv .venv-local "
            "&& . .venv-local/bin/activate && .venv-local/bin/pip install fastapi"
        )
        assert rb["setup_fallback"] == (
            'cd "/mnt/host/IDEA-1/backend" && rm -rf .venv-local && '
            "python3 -m venv .venv-local "
            "&& . .venv-local/bin/activate && .venv-local/bin/pip install -r requirements.txt"
        )
        assert rb["workdir"] == "/mnt/host/IDEA-1/backend"
        assert rb["venv_dir"] == "/mnt/host/IDEA-1/backend/.venv"
        assert rb["setup_argv"] == [
            "python3",
            "-m",
            "venv",
            "--upgrade",
            "/mnt/host/IDEA-1/backend/.venv",
        ]
        assert rb["pip_argv"] == [
            "/mnt/host/IDEA-1/backend/.venv/bin/pip",
            "install",
            "-r",
            "requirements.txt",
        ]
        assert rb["pip_fallback_argv"] == [
            "/mnt/host/IDEA-1/backend/.venv/bin/pip",
            "install",
            "fastapi",
        ]
        assert rb["run_argv"] == [
            "/mnt/host/IDEA-1/backend/.venv/bin/python",
            "-m",
            "uvicorn",
            "src.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8001",
        ]
        assert rb["run"] == (
            'cd "/mnt/host/IDEA-1/backend" && . .venv-local/bin/activate '
            "&& python3 -m uvicorn src.main:app --host 0.0.0.0 --port 8001"
        )
        # The supervised interpreter stays in `.venv`; only the pasteable
        # commands move to `.venv-local`.
        for display in (rb["setup"], rb["setup_fallback"], rb["run"]):
            assert ".venv/bin" not in display
            assert " .venv " not in display

    def test_container_argv_uses_container_root(self):
        from app.tasks.ollama_tasks import _derive_runbook

        rb = _derive_runbook(
            self._FILES,
            '["python", "-m", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8001"]',
            "/mnt/host/IDEA-1",
            "/app/projects/IDEA-1",
        )
        assert rb is not None
        # Display strings stay host-native for pasting...
        assert rb["workdir"] == "/mnt/host/IDEA-1/backend"
        assert rb["run"].startswith('cd "/mnt/host/IDEA-1/backend"')
        # ...while supervision argv is container-native for the runner.
        assert rb["workdir_container"] == "/app/projects/IDEA-1/backend"
        assert rb["run_argv"][0] == "/app/projects/IDEA-1/backend/.venv/bin/python"
        assert rb["setup_argv"][-1] == "/app/projects/IDEA-1/backend/.venv"

    def test_nested_entry_rewrites_with_start_dir(self):
        from app.tasks.ollama_tasks import _derive_runbook

        files = [
            {"path": "backend/src/app.py", "content": "print('hi')\n"},
            {"path": "backend/requirements.txt", "content": "flask\n"},
        ]
        rb = _derive_runbook(files, '["python", "app.py"]', "/h", start_dir="backend")
        assert rb is not None
        assert rb["workdir"] == "/h/backend"
        assert (
            rb["run"]
            == 'cd "/h/backend" && . .venv-local/bin/activate && python3 src/app.py'
        )
        assert rb["run_argv"] == ["/h/backend/.venv/bin/python", "src/app.py"]

    def test_unresolvable_or_requirementless_returns_none(self):
        from app.tasks.ollama_tasks import _derive_runbook

        assert _derive_runbook(self._FILES, "run-the-thing --fast", "/h") is None
        assert _derive_runbook([], "python app.py", "/h") is None
        assert _derive_runbook(self._FILES, "", "/h") is None
        assert _derive_runbook(self._FILES, "python app.py", "") is None
        # Stdlib-only app (no requirements): setup-less runbook, system python.
        rb = _derive_runbook(
            [{"path": "src/app.py", "content": "x"}],
            '["python", "src/app.py"]',
            "/h",
        )
        assert rb is not None
        assert rb["setup"] is None
        assert rb["run"] == 'cd "/h" && python3 src/app.py'
        # Bare interpreter: the runner resolves it against its own PATH.
        assert rb["run_argv"] == ["python3", "src/app.py"]
        assert rb["setup_argv"] == []

    def test_bare_runner_and_flask_argv(self):
        from app.tasks.ollama_tasks import _derive_runbook

        files = [
            {
                "path": "app.py",
                "content": "from flask import Flask\napp = Flask(__name__)\n",
            },
            {"path": "requirements.txt", "content": "flask\n"},
        ]
        # `python -m flask --app app run` resolves the app module.
        rb = _derive_runbook(
            files,
            "python3 -m flask --app app run --host 0.0.0.0 --port 5000",
            "/h",
            "/c",
        )
        assert rb is not None
        assert rb["workdir_container"] == "/c"
        assert rb["run_argv"] == [
            "/c/.venv/bin/python",
            "-m",
            "flask",
            "--app",
            "app",
            "run",
            "--host",
            "0.0.0.0",
            "--port",
            "5000",
        ]
        # Bare `uvicorn` (no python prefix) still gets an argv.
        rb = _derive_runbook(files, "uvicorn app:app --port 8000", "/h")
        assert rb is not None
        assert rb["run_argv"] == [
            "/h/.venv/bin/python",
            "-m",
            "uvicorn",
            "app:app",
            "--port",
            "8000",
        ]

    def test_npm_start_gets_argv_and_install(self):
        from app.tasks.ollama_tasks import _derive_runbook

        rb = _derive_runbook(
            [
                {
                    "path": "package.json",
                    "content": '{"scripts": {"start": "node server.js"}}',
                },
                {"path": "server.js", "content": "x"},
            ],
            "npm start",
            "/h",
        )
        assert rb is not None
        assert rb["run_argv"] == ["npm", "start"]
        assert rb["setup"] == 'cd "/h" && npm install'
        assert rb["setup_argv"] == ["npm", "install"]
        assert rb["pip_argv"] == []

    def test_pretty_cmd(self):
        from app.tasks.ollama_tasks import _pretty_cmd

        assert _pretty_cmd(["python", "app.py"]) == "python3 app.py"
        assert _pretty_cmd('["python", "-m", "uvicorn"]') == "python3 -m uvicorn"
        assert _pretty_cmd("python3 -m uvicorn x") == "python3 -m uvicorn x"
        assert _pretty_cmd("cd /d && python app.py") == "cd /d && python3 app.py"
        assert _pretty_cmd("/usr/bin/python app.py") == "/usr/bin/python app.py"


class TestManagedApps:
    def _written_version(self, idea, target, tmp_path, port=None):
        import socket as _socket
        import sys as _sys

        if port is None:
            sock = _socket.socket()
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
        row = SecondaryActionResult(
            idea_id=idea.id,
            action_type="BUILD_CODE",
            model_used="llama3:8b",
            provider_used="ollama",
            result_data={
                "summary": "Sleep demo app for supervision tests.",
                "files": [{"path": "app.py", "content": "x"}],
                "written": True,
                "target_name": "repo",
                "target_path": str(tmp_path),
                "target_host_path": str(tmp_path),
                "start_command": "python app.py",
                "port": port,
                "runbook": {
                    "setup": None,
                    "run": "sleep demo",
                    "workdir": str(tmp_path),
                    "workdir_container": str(tmp_path),
                    "run_argv": [
                        _sys.executable,
                        "-c",
                        "import time; time.sleep(60)",
                    ],
                },
            },
            version=1,
            is_current=True,
            target_id=target.id,
            target_name="repo",
            instance_id=idea.instance_id,
        )
        db.session.add(row)
        db.session.commit()
        return row

    def _setup(self, app, email, tmp_path):
        from app.models import ManagedApp

        with app.app_context():
            inst = make_instance(95, "MA")
            idea = seed_idea(db, inst.id, email=email)
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            self._written_version(idea, target, tmp_path)
            iid, idea_id, tid = inst.id, idea.id, target.id
        return iid, idea_id, tid

    def test_upsert_creates_from_written(self, app, client, tmp_path):
        iid, idea_id, tid = self._setup(app, "ma@t.test", tmp_path)
        headers = login(client, "ma@t.test", str(iid))
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps",
            json={"idea_id": str(idea_id), "target_id": str(tid)},
            headers=headers,
        )
        assert res.status_code == 201, res.get_json()
        body = res.get_json()["data"]["app"]
        assert body["state"] == "stopped"
        assert "python" in body["spec"]["run_argv"][0].split("/")[-1]
        assert body["live"]["state"] == "stopped"

    def test_spec_open_url_prefers_frontend(self, tmp_path):
        from types import SimpleNamespace

        from app.routes.instances import _spec_from_build_version

        version_row = SimpleNamespace(
            result_data={
                "written": True,
                "target_path": str(tmp_path),
                "target_host_path": str(tmp_path),
                "start_command": "python app.py",
                "app_url": "http://localhost:8001",
                "port": 8001,
                "frontend_url": "http://localhost:3000",
                "frontend_port": 3000,
                "files": [
                    {"path": "app.py", "content": "x"},
                    {"path": "frontend/src/index.html", "content": "<h1>hi</h1>"},
                ],
                "frontend_port": 3000,
            }
        )
        target = SimpleNamespace(path=str(tmp_path))
        spec, display, err = _spec_from_build_version(version_row, target, "IDEA-1")
        assert err is None
        # Health still polls the API; Open goes to the human UI.
        from app.tasks.ollama_tasks import _host_network_ip

        assert spec["health_url"] == f"http://{_host_network_ip()}:8001"
        assert spec["open_url"] == f"http://{_host_network_ip()}:3000"
        assert spec["frontend_run_argv"]

    def test_spec_repairs_old_nested_runbook(self, tmp_path):
        """An old row that cd's to the repo root and runs app.py is fixed."""
        import os
        from types import SimpleNamespace

        from app.routes.instances import _spec_from_build_version

        os.makedirs(tmp_path / "backend" / "src", exist_ok=True)
        (tmp_path / "backend" / "src" / "app.py").write_text("print('hi')\n")
        (tmp_path / "backend" / "requirements.txt").write_text("flask\n")

        version_row = SimpleNamespace(
            result_data={
                "written": True,
                "target_path": str(tmp_path),
                "target_host_path": str(tmp_path),
                "start_command": "python app.py",
                "app_url": "http://localhost:8000",
                "port": 8000,
                "runbook": {
                    "workdir": str(tmp_path),
                    "workdir_container": str(tmp_path),
                    "run_argv": ["/bin/python", "app.py"],
                    "setup_argv": [],
                    "pip_argv": [],
                    "run": f'cd "{tmp_path}" && python3 app.py',
                },
                "files": [
                    {"path": "backend/src/app.py", "content": "print('hi')\n"},
                ],
            }
        )
        target = SimpleNamespace(path=str(tmp_path))
        spec, display, err = _spec_from_build_version(version_row, target, "IDEA-1")
        assert err is None
        assert spec["workdir"].endswith("/backend/src")
        assert spec["run_argv"][-1] == "app.py"
        assert "app.py" in display
        from types import SimpleNamespace

        from app.routes.instances import _spec_from_build_version

        version_row = SimpleNamespace(
            result_data={
                "written": True,
                "target_path": str(tmp_path),
                "target_host_path": str(tmp_path),
                "start_command": "python app.py",
                "app_url": "http://localhost:8001",
                "port": 8001,
                "files": [{"path": "app.py", "content": "x"}],
            }
        )
        target = SimpleNamespace(path=str(tmp_path))
        spec, display, err = _spec_from_build_version(version_row, target, "IDEA-1")
        assert err is None
        from app.tasks.ollama_tasks import _host_network_ip

        assert spec["open_url"] == f"http://{_host_network_ip()}:8001"

    def test_spec_installs_requirements_added_after_write(self, tmp_path):
        """BUG.137: a repair-created requirements.txt needs a pip step even
        when the stored runbook was derived from a manifest without one."""
        from types import SimpleNamespace

        from app.routes.instances import _spec_from_build_version

        (tmp_path / "backend" / "src").mkdir(parents=True)
        (tmp_path / "backend" / "src" / "app.py").write_text(
            "from flask_cors import CORS\n"
        )
        (tmp_path / "backend" / "requirements.txt").write_text("Flask-Cors\n")
        row = SimpleNamespace(
            result_data={
                "written": True,
                "target_path": str(tmp_path),
                "target_host_path": str(tmp_path),
                "start_command": "python3 src/app.py",
                "app_url": "http://localhost:8001",
                "port": 8001,
                "runbook": {
                    "workdir": str(tmp_path / "backend"),
                    "workdir_container": str(tmp_path / "backend"),
                    "run_argv": ["python3", "src/app.py"],
                    "setup_argv": [],
                    "pip_argv": [],
                    "run": f'cd "{tmp_path}/backend" && python3 src/app.py',
                },
                "files": [{"path": "backend/src/app.py", "content": "x"}],
            }
        )
        spec, _display, err = _spec_from_build_version(
            row, SimpleNamespace(path=str(tmp_path)), "IDEA-4794"
        )
        assert err is None
        assert spec["pip_argv"], "repair-added requirements must be installed"

    def test_spec_rederives_command_for_legacy_row(self, tmp_path):
        """Rows written before entry-point inference still become runnable."""
        from types import SimpleNamespace

        from app.routes.instances import _spec_from_build_version

        version_row = SimpleNamespace(
            result_data={
                "written": True,
                "target_path": str(tmp_path),
                "target_host_path": str(tmp_path),
                "start_command": None,
                "port": None,
                "runbook": None,
                "files": [
                    {
                        "path": "app.py",
                        "content": "from flask import Flask\napp = Flask(__name__)\n",
                    },
                    {"path": "templates/index.html", "content": "<h1>hi</h1>"},
                ],
            }
        )
        target = SimpleNamespace(path=str(tmp_path))
        spec, display, err = _spec_from_build_version(version_row, target, "IDEA-1")
        assert err is None
        assert spec["run_argv"][:3] == ["python3", "-m", "flask"]
        assert "--port" in spec["run_argv"]
        # The inferred port keeps the open URL honest.
        assert spec["open_url"].endswith(":5000")

    def test_upsert_requires_written_version(self, app, client, tmp_path):
        with app.app_context():
            inst = make_instance(96, "MB")
            idea = seed_idea(db, inst.id, email="mb@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            iid, idea_id, tid = inst.id, idea.id, target.id
        headers = login(client, "mb@t.test", str(iid))
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps",
            json={"idea_id": str(idea_id), "target_id": str(tid)},
            headers=headers,
        )
        assert res.status_code == 400
        assert "confirm" in res.get_json()["message"].lower()

    def test_managed_apps_admin_only(self, app, client, tmp_path):
        with app.app_context():
            inst = make_instance(96, "MC")
            idea = seed_idea(db, inst.id, email="mc@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            self._written_version(idea, target, tmp_path)
            viewer = make_user("viewer@t.test")
            grant(viewer, inst, "USER")
            db.session.commit()
            iid, idea_id, tid = inst.id, idea.id, target.id
        headers = login(client, "viewer@t.test", str(iid))
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps",
            json={"idea_id": str(idea_id), "target_id": str(tid)},
            headers=headers,
        )
        assert res.status_code in (403, 404)

    def test_start_stop_cycle(self, app, client, tmp_path):
        iid, idea_id, tid = self._setup(app, "md@t.test", tmp_path)
        headers = login(client, "md@t.test", str(iid))
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps",
            json={"idea_id": str(idea_id), "target_id": str(tid)},
            headers=headers,
        )
        app_id = res.get_json()["data"]["app"]["id"]
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps/{app_id}/start",
            headers=headers,
        )
        assert res.status_code == 202, res.get_json()
        res = client.get(f"/api/v1/instances/{iid}/managed-apps", headers=headers)
        apps = res.get_json()["data"]["apps"]
        assert apps[0]["live"]["state"] == "running"
        assert apps[0]["live"]["pid"]
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps/{app_id}/stop",
            headers=headers,
        )
        # Stop runs on a worker (pids are container-local); eager tests
        # run it inline, prod polls the list like the UI does.
        assert res.status_code == 202, res.get_json()
        res = client.get(f"/api/v1/instances/{iid}/managed-apps", headers=headers)
        assert res.get_json()["data"]["apps"][0]["live"]["state"] == "stopped"
        res = client.get(
            f"/api/v1/instances/{iid}/managed-apps/{app_id}/logs?lines=50",
            headers=headers,
        )
        assert res.status_code == 200
        assert isinstance(res.get_json()["data"]["lines"], list)

    def test_start_twice_does_not_launch_twins(self, app, client, tmp_path):
        iid, idea_id, tid = self._setup(app, "me@t.test", tmp_path)
        headers = login(client, "me@t.test", str(iid))
        res = client.post(
            f"/api/v1/instances/{iid}/managed-apps",
            json={"idea_id": str(idea_id), "target_id": str(tid)},
            headers=headers,
        )
        app_id = res.get_json()["data"]["app"]["id"]
        try:
            res = client.post(
                f"/api/v1/instances/{iid}/managed-apps/{app_id}/start",
                headers=headers,
            )
            assert res.status_code == 202
            # The start response predates the worker: poll the list for
            # the live state (same as the UI does).
            res = client.get(f"/api/v1/instances/{iid}/managed-apps", headers=headers)
            first_pid = res.get_json()["data"]["apps"][0]["live"]["pid"]
            assert first_pid
            res = client.post(
                f"/api/v1/instances/{iid}/managed-apps/{app_id}/start",
                headers=headers,
            )
            assert res.status_code == 200
            body = res.get_json()["data"]
            assert body.get("already") is True
            assert body["app"]["live"]["pid"] == first_pid
        finally:
            client.post(
                f"/api/v1/instances/{iid}/managed-apps/{app_id}/stop",
                headers=headers,
            )

    def test_task_refuses_without_argv(self, celery_app):
        from app.models import ManagedApp
        from app.tasks.supervision_tasks import start_managed_app

        with celery_app.app_context():
            inst = make_instance(97, "ME")
            idea = seed_idea(db, inst.id, email="me@t.test")
            row = ManagedApp(
                instance_id=inst.id,
                idea_id=idea.id,
                state="stopped",
                spec={},
            )
            db.session.add(row)
            db.session.commit()
            rid = row.id
            start_managed_app(str(rid))
            db.session.expire_all()
            got = db.session.get(ManagedApp, rid)
            assert got.state == "failed"
            assert "confirm the build" in (got.last_error or "")


class TestInjectRootRoute:
    def test_injects_root_route(self, celery_app, tmp_path):
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(100, "IR")
            idea = seed_idea(db, inst.id, email="ir@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import _write_confirmed_build

            manifest = {
                "summary": "Implement a minimal Flask app with a single route.",
                "files": [
                    {
                        "path": "app.py",
                        "content": "from flask import Flask\napp = Flask(__name__)\n",
                    }
                ],
            }
            row = SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="m",
                provider_used="p",
                result_data={**manifest, "written": False, "target_id": str(target.id)},
                version=1,
                is_current=True,
                target_id=str(target.id),
                target_name=target.name,
                instance_id=idea.instance_id,
            )
            db.session.add(row)
            db.session.commit()

            _write_confirmed_build(idea, target, str(tmp_path), None)
            content = (tmp_path / "app.py").read_text()
            assert "@app.route('/')" in content or '@app.route("/")' in content
            assert "@app.route('/upload'" in content
            # Verification starts the app in eager mode; clean it up so
            # the test suite does not leak a listener on a host port.
            from app.models import ManagedApp
            from app.tasks.supervision_tasks import stop_managed_app

            for app_row in ManagedApp.query.all():
                spec = app_row.spec or {}
                if str(spec.get("workdir") or "").startswith(str(tmp_path)):
                    stop_managed_app.run(str(app_row.id))


class TestAgenticScaffoldOnWrite:
    def test_confirm_write_adds_scaffold_and_keeps_custom_agent_files(
        self, celery_app, tmp_path
    ):
        """REQ.149: preview/write ship contract-backed guardrails without
        overwriting a user's existing agent instructions."""
        from app.models import ManagedApp, SecondaryActionResult
        from app.tasks.ollama_tasks import _write_confirmed_build
        from app.tasks.supervision_tasks import stop_managed_app

        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(120, "AS")
            idea = seed_idea(db, inst.id, email="as@t.test")
            design = SecondaryActionResult(
                idea_id=idea.id,
                action_type="DESIGN_DOC",
                model_used="llama3:8b",
                provider_used="ollama",
                result_data={
                    "api_only": True,
                    "screen_specs": [{"name": "Home", "purpose": "List readings"}],
                    "entity_specs": [{"name": "Reading", "fields": ["time", "value"]}],
                    "endpoint_specs": [{"method": "GET", "path": "/api/readings"}],
                },
                version=1,
                is_current=True,
                instance_id=idea.instance_id,
            )
            db.session.add(design)
            target = seed_target(inst.id, path=str(tmp_path))
            custom = tmp_path / ".opencode" / "agent" / "reviewer.md"
            custom.parent.mkdir(parents=True)
            custom.write_text("# Team review rules\n")
            manifest = {
                "summary": "Implement a minimal Flask app with a single route.",
                "files": [
                    {
                        "path": "app.py",
                        "content": "from flask import Flask\napp = Flask(__name__)\n",
                    }
                ],
            }
            row = SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="m",
                provider_used="p",
                result_data={**manifest, "written": False, "target_id": str(target.id)},
                version=1,
                is_current=True,
                target_id=str(target.id),
                target_name=target.name,
                instance_id=idea.instance_id,
            )
            db.session.add(row)
            db.session.commit()

            _write_confirmed_build(idea, target, str(tmp_path), None)
            for rel in (
                "AGENTS.md",
                ".gitignore",
                "opencode.json",
                ".opencode/agent/reviewer.md",
                ".opencode/agent/explorer.md",
            ):
                assert (tmp_path / rel).is_file(), rel
            assert custom.read_text() == "# Team review rules\n"
            agents = (tmp_path / "AGENTS.md").read_text()
            assert "Authoritative contract" in agents
            assert "Home: List readings" in agents
            assert "- GET /api/readings" in agents
            assert "Invariants" in agents
            assert "SQLALCHEMY_DATABASE_URI" in agents
            from app.services.build_opencode_config import SCAFFOLD_FILES

            assert (tmp_path / "opencode.json").read_text() == SCAFFOLD_FILES[
                "opencode.json"
            ]

            for app_row in ManagedApp.query.all():
                spec = app_row.spec or {}
                if str(spec.get("workdir") or "").startswith(str(tmp_path)):
                    stop_managed_app.run(str(app_row.id))


class TestPortRewriteOnConfirm:
    def test_rewrites_hardcoded_port(self, celery_app, tmp_path, monkeypatch):
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(101, "PR")
            idea = seed_idea(db, inst.id, email="pr@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            import app.services.build_service as bs
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import _write_confirmed_build

            monkeypatch.setattr(bs, "port_in_use", lambda p: p == 8000)

            manifest = {
                "summary": "Implement a minimal Flask app with a single route.",
                "files": [
                    {
                        "path": "app.py",
                        "content": "from flask import Flask\napp = Flask(__name__)\nif __name__ == '__main__':\n    app.run(port=8000)\n",
                    }
                ],
            }
            row = SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="m",
                provider_used="p",
                result_data={**manifest, "written": False, "target_id": str(target.id)},
                version=1,
                is_current=True,
                target_id=str(target.id),
                target_name=target.name,
                instance_id=idea.instance_id,
            )
            db.session.add(row)
            db.session.commit()

            _write_confirmed_build(idea, target, str(tmp_path), None)
            content = (tmp_path / "app.py").read_text()
            assert "port=8000" not in content
            assert "port=8001" in content or "port=800" in content

    def test_confirmed_build_avoids_port_claimed_by_another_build(
        self, celery_app, tmp_path, monkeypatch
    ):
        celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
        with celery_app.app_context():
            inst = make_instance(102, "PB")
            other = seed_idea(db, inst.id, email="other@t.test")
            db.session.add(
                SecondaryActionResult(
                    idea_id=other.id,
                    action_type="BUILD_CODE",
                    model_used="m",
                    provider_used="p",
                    result_data={
                        "written": True,
                        "port": 5000,
                        "app_url": "http://192.0.2.1:5000",
                    },
                    version=1,
                    is_current=True,
                    target_id=str(uuid.uuid4()),
                    target_name="other",
                    instance_id=other.instance_id,
                )
            )
            db.session.commit()
            idea = seed_idea(db, inst.id, email="pb@t.test")
            seed_design(idea)
            target = seed_target(inst.id, path=str(tmp_path))
            import app.services.build_service as bs
            from app.tasks.ollama_tasks import _write_confirmed_build

            # Only the registry knows 5000 is taken: nothing is listening.
            monkeypatch.setattr(bs, "port_in_use", lambda p: False)
            manifest = {
                "summary": "Implement a minimal Flask app with a single route.",
                "files": [
                    {
                        "path": "app.py",
                        "content": "from flask import Flask\napp = Flask(__name__)\n"
                        "@app.route('/')\ndef index():\n    return 'ok'\n"
                        "if __name__ == '__main__':\n"
                        "    app.run(host='0.0.0.0', port=5000)\n",
                    }
                ],
            }
            row = SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="m",
                provider_used="p",
                result_data={**manifest, "written": False, "target_id": str(target.id)},
                version=1,
                is_current=True,
                target_id=str(target.id),
                target_name=target.name,
                instance_id=idea.instance_id,
            )
            db.session.add(row)
            db.session.commit()

            _write_confirmed_build(idea, target, str(tmp_path), None)
            db.session.expire_all()
            written = SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type="BUILD_CODE", is_current=True
            ).first()
            assert written.result_data["written"] is True
            assert written.result_data["port"] == 5001
            assert written.result_data["port_requested"] == 5000
            assert written.result_data["port_changed"] is True
            assert written.result_data["app_url"].endswith(":5001")
            runbook = written.result_data["runbook"]
            assert "--port 5001" in runbook["run"]
            assert "--port 5001" in runbook["command"]
            assert "5001" in runbook["run_argv"]
            assert "5000" not in runbook["run_argv"]
            assert "port=5001" in (tmp_path / "app.py").read_text()
            assert any(
                "assigned to another app" in line
                for line in written.result_data.get("write_report") or []
            )


class TestUploadCreatesIdea:
    def test_upload_valid_md(self, app, client, tmp_path):
        with app.app_context():
            from app.models import User

            u = User.query.filter_by(email="admin@test.local").first()
            if u is None:
                u = User(email="admin@test.local")
                u.set_password("password123")
                u.can_create_ideas = True
                db.session.add(u)
                db.session.commit()
        # login
        resp = client.post(
            "/api/v1/login",
            json={"email": "admin@test.local", "password": "password123"},
        )
        assert resp.status_code == 200
        token = resp.get_json()["data"]["access_token"]
        import io

        data = {"file": (io.BytesIO(b"# Hello\n\nTest content"), "test.md")}
        resp = client.post(
            "/api/v1/ideas/upload",
            data=data,
            content_type="multipart/form-data",
            headers={"Authorization": "Bearer " + token},
        )
        assert resp.status_code == 201, resp.get_json()
        body = resp.get_json()["data"]
        assert body["prompt_title"] == "test"
        assert "Test content" in (body.get("content") or body.get("raw_content") or "")

    def test_upload_valid_txt(self, app, client, tmp_path):
        with app.app_context():
            from app.models import User

            u = User.query.filter_by(email="admin@test.local").first()
            if u is None:
                u = User(email="admin@test.local")
                u.set_password("password123")
                u.can_create_ideas = True
                db.session.add(u)
                db.session.commit()
        resp = client.post(
            "/api/v1/login",
            json={"email": "admin@test.local", "password": "password123"},
        )
        assert resp.status_code == 200
        token = resp.get_json()["data"]["access_token"]
        import io

        data = {"file": (io.BytesIO(b"Plain text idea content"), "notes.txt")}
        resp = client.post(
            "/api/v1/ideas/upload",
            data=data,
            content_type="multipart/form-data",
            headers={"Authorization": "Bearer " + token},
        )
        assert resp.status_code == 201, resp.get_json()
        body = resp.get_json()["data"]
        assert body["prompt_title"] == "notes"
        assert "Plain text idea content" in (
            body.get("content") or body.get("raw_content") or ""
        )

    def test_upload_oversized(self, app, client):
        with app.app_context():
            from app.models import User

            u = User.query.filter_by(email="admin@test.local").first()
            if u is None:
                u = User(email="admin@test.local")
                u.set_password("password123")
                u.can_create_ideas = True
                db.session.add(u)
                db.session.commit()
        resp = client.post(
            "/api/v1/login",
            json={"email": "admin@test.local", "password": "password123"},
        )
        token = resp.get_json()["data"]["access_token"]
        import io

        big = b"x" * (10 * 1024 * 1024 + 1)
        data = {"file": (io.BytesIO(big), "big.md")}
        resp = client.post(
            "/api/v1/ideas/upload",
            data=data,
            content_type="multipart/form-data",
            headers={"Authorization": "Bearer " + token},
        )
        assert resp.status_code in (400, 413)

    def test_upload_non_md(self, app, client):
        with app.app_context():
            from app.models import User

            u = User.query.filter_by(email="admin@test.local").first()
            if u is None:
                u = User(email="admin@test.local")
                u.set_password("password123")
                u.can_create_ideas = True
                db.session.add(u)
                db.session.commit()
        resp = client.post(
            "/api/v1/login",
            json={"email": "admin@test.local", "password": "password123"},
        )
        token = resp.get_json()["data"]["access_token"]
        import io

        data = {"file": (io.BytesIO(b"hello"), "test.csv")}
        resp = client.post(
            "/api/v1/ideas/upload",
            data=data,
            content_type="multipart/form-data",
            headers={"Authorization": "Bearer " + token},
        )
        assert resp.status_code == 400

    def test_upload_binary(self, app, client):
        with app.app_context():
            from app.models import User

            u = User.query.filter_by(email="admin@test.local").first()
            if u is None:
                u = User(email="admin@test.local")
                u.set_password("password123")
                u.can_create_ideas = True
                db.session.add(u)
                db.session.commit()
        resp = client.post(
            "/api/v1/login",
            json={"email": "admin@test.local", "password": "password123"},
        )
        token = resp.get_json()["data"]["access_token"]
        import io

        data = {"file": (io.BytesIO(b"\x00\x01\x02"), "test.md")}
        resp = client.post(
            "/api/v1/ideas/upload",
            data=data,
            content_type="multipart/form-data",
            headers={"Authorization": "Bearer " + token},
        )
        assert resp.status_code == 400


def test_confirm_skips_auto_review_while_another_build_is_active(celery_app, tmp_path):
    """REQ.134: auto-review waits when another BUILD_CODE run is active."""
    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    celery_app.config["AUTO_BUILD_REVIEW"] = True
    with celery_app.app_context():
        inst = make_instance(146, "BRB")
        idea = seed_idea(db, inst.id, email="brb@t.test")
        seed_design(idea)
        target = seed_target(inst.id, path=str(tmp_path))
        tid, idea_id = target.id, idea.id
        from app.models import PromptRunStatus
        from app.tasks.ollama_tasks import run_secondary_action

        db.session.add(
            PromptRun(
                prompt_config_id=None,
                action_type="BUILD_CODE",
                idea_id=idea.id,
                triggered_by="manual",
                status=PromptRunStatus.PENDING,
            )
        )
        db.session.commit()
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(MANIFEST)
            }
            run_secondary_action(
                str(idea_id), "BUILD_CODE", extra_context={"target_id": str(tid)}
            )
            with patch("app.services.idea_helpers._enqueue_action") as enqueue:
                run_secondary_action(
                    str(idea_id),
                    "BUILD_CODE",
                    extra_context={"target_id": str(tid), "confirm_build": True},
                )
        enqueue.assert_not_called()


def test_build_repair_prompt_uses_test_failure_context(celery_app, tmp_path):
    """REQ.139: test failures reach the BUILD_CODE prompt as repair feedback."""
    from app.tasks.ollama_tasks import run_secondary_action

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(283, "Test feedback")
        idea = seed_idea(db, inst.id, email="test-feedback@t.test", status="SHIP")
        seed_design(idea)
        target = seed_target(inst.id, path=str(tmp_path))
        idea_id, target_id = str(idea.id), str(target.id)

    with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
        client = MagicMock()
        mock_cls.return_value = client
        client.generate_sync.return_value = {"response": json.dumps(MANIFEST)}
        with celery_app.app_context():
            run_secondary_action(
                idea_id,
                "BUILD_CODE",
                extra_context={
                    "target_id": target_id,
                    "repair_feedback": "POST /upload -> 400 (expected 2xx)",
                    "repair_failure_kind": "test_failure",
                },
            )
        prompt = client.generate_sync.call_args.kwargs["prompt"]
        assert "PREVIOUS BUILD FAILED TESTS" in prompt
        assert "POST /upload -> 400" in prompt
        assert "do not rewrite the generated tests" in prompt


def test_build_prompt_includes_user_comment_requirements(celery_app, tmp_path):
    """REQ.140: non-ignored comments are explicit build requirements."""
    from app.models import Comment
    from app.tasks.ollama_tasks import run_secondary_action

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(284, "Sticky")
        idea = seed_idea(db, inst.id, email="sticky@t.test", status="SHIP")
        seed_design(idea)
        target = seed_target(inst.id, path=str(tmp_path))
        from app.models import User, UserRole

        commenter = User(email="sticky-comment@t.test", role=UserRole.USER)
        commenter.set_password("password123")
        db.session.add(commenter)
        db.session.flush()
        db.session.add(
            Comment(
                idea_id=idea.id,
                instance_id=inst.id,
                user_id=commenter.id,
                body="Use the styles shown on https://ui.shadcn.com/",
                scope="idea",
            )
        )
        db.session.commit()
        idea_id, target_id = str(idea.id), str(target.id)

    with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
        client = MagicMock()
        mock_cls.return_value = client
        client.generate_sync.return_value = {"response": json.dumps(MANIFEST)}
        with celery_app.app_context():
            run_secondary_action(
                idea_id,
                "BUILD_CODE",
                extra_context={"target_id": target_id},
            )
        prompt = client.generate_sync.call_args.kwargs["prompt"]
        assert "USER REQUIREMENTS (from comments" in prompt
        assert "ui.shadcn.com" in prompt


def test_build_preview_rejected_when_contract_route_missing(celery_app, tmp_path):
    """REQ.142: missing contracted routes block the preview."""
    from app.tasks.ollama_tasks import run_secondary_action

    celery_app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    with celery_app.app_context():
        inst = make_instance(285, "Contract")
        idea = seed_idea(db, inst.id, email="contract@t.test", status="SHIP")
        row = seed_design(idea)
        row.result_data = {
            **(row.result_data or {}),
            "endpoint_specs": [
                {"method": "POST", "path": "/analyze"},
            ],
        }
        db.session.commit()
        target = seed_target(inst.id, path=str(tmp_path))
        idea_id, target_id = str(idea.id), str(target.id)

    with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
        client = MagicMock()
        mock_cls.return_value = client
        client.generate_sync.return_value = {"response": json.dumps(MANIFEST)}
        from app.tasks.ollama_tasks import _PipelineStepFailed

        with celery_app.app_context():
            with pytest.raises(_PipelineStepFailed):
                run_secondary_action(
                    idea_id, "BUILD_CODE", extra_context={"target_id": target_id}
                )
            stored = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE", is_current=True
            ).first()
            assert stored is None
