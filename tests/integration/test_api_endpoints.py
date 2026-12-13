import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import pytest

from app.models import Idea, PromptConfig, SecondaryActionResult, User, UserRole, Vote


class TestAuthEndpoints:
    def test_register_success(self, client):
        resp = client.post(
            "/api/v1/register",
            json={"email": "new@test.com", "password": "password123"},
        )
        assert resp.status_code == 201
        data = resp.get_json()["data"]
        assert data["user"]["email"] == "new@test.com"
        assert "access_token" in data
        assert "refresh_token" in data

    def test_register_duplicate_email(self, client):
        client.post(
            "/api/v1/register",
            json={"email": "dup@test.com", "password": "password123"},
        )
        resp = client.post(
            "/api/v1/register",
            json={"email": "dup@test.com", "password": "password123"},
        )
        assert resp.status_code == 409

    def test_register_short_password(self, client):
        resp = client.post(
            "/api/v1/register", json={"email": "test@test.com", "password": "short"}
        )
        assert resp.status_code == 400

    def test_login_success(self, client):
        client.post(
            "/api/v1/register",
            json={"email": "login@test.com", "password": "password123"},
        )
        resp = client.post(
            "/api/v1/login", json={"email": "login@test.com", "password": "password123"}
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["access_token"]

    def test_login_wrong_password(self, client):
        client.post(
            "/api/v1/register",
            json={"email": "login@test.com", "password": "password123"},
        )
        resp = client.post(
            "/api/v1/login", json={"email": "login@test.com", "password": "wrongpass"}
        )
        assert resp.status_code == 401

    def test_me_requires_token(self, client):
        resp = client.get("/api/v1/me")
        assert resp.status_code == 401

    def test_me_with_token(self, client, auth_user):
        _email, token = auth_user
        resp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert resp.get_json()["data"]["user"]["email"] == "user@example.com"

    def test_refresh_token(self, client):
        reg = client.post(
            "/api/v1/register",
            json={"email": "refresh@test.com", "password": "password123"},
        )
        assert reg.status_code == 201
        refresh = reg.get_json()["data"]["refresh_token"]
        # Contract: refresh token goes in the JSON body, not the header.
        resp = client.post("/api/v1/refresh", json={"refresh_token": refresh})
        assert resp.status_code == 200
        assert "access_token" in resp.get_json()["data"]

    def test_logout(self, client, auth_user):
        _email, token = auth_user
        resp = client.post(
            "/api/v1/logout", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200


class TestPromptEndpoints:
    def test_list_prompts_admin(self, admin_client):
        resp = admin_client.get("/api/v1/prompts")
        assert resp.status_code == 200
        assert "prompts" in resp.get_json()["data"]

    def test_list_prompts_user_allowed(self, client, auth_user):
        # Listing is @token_required (not admin-only); creating is.
        _email, token = auth_user
        resp = client.get(
            "/api/v1/prompts", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200

    def test_create_prompt_admin(self, admin_client):
        resp = admin_client.post(
            "/api/v1/prompts",
            json={
                "title": "Test Prompt",
                "prompt_body": "Generate an idea about {{topic}}",
                "interval_minutes": 1440,
                "model_name": "llama3:8b",
                "temperature": 0.7,
                "top_p": 0.95,
                "repeat_penalty": 1.2,
                "num_predict": 500,
                "seed": 42,
                "keep_alive": "30m",
                "is_active": True,
            },
        )
        assert resp.status_code == 201
        data = resp.get_json()["data"]
        assert data["title"] == "Test Prompt"
        assert data["top_p"] == 0.95
        assert data["repeat_penalty"] == 1.2
        assert data["num_predict"] == 500
        assert data["seed"] == 42
        assert data["keep_alive"] == "30m"

    def test_create_prompt_slack_channel(self, admin_client):
        resp = admin_client.post(
            "/api/v1/prompts",
            json={
                "title": "Slack Prompt",
                "prompt_body": "Test",
                "interval_minutes": 60,
                "model_name": "llama3:8b",
                "slack_channel": "#ideas",
                "is_active": False,
            },
        )
        assert resp.status_code == 201
        assert resp.get_json()["data"]["slack_channel"] == "#ideas"

        for bad in ("not a channel", "x" * 81):
            resp = admin_client.post(
                "/api/v1/prompts",
                json={
                    "title": "Bad Channel",
                    "prompt_body": "Test",
                    "interval_minutes": 60,
                    "model_name": "llama3:8b",
                    "slack_channel": bad,
                    "is_active": False,
                },
            )
            assert resp.status_code == 400

    def test_create_prompt_temperature_out_of_range(
        self, admin_client
    ):  # API must 400, not silently clamp (same rule as interval_minutes).
        for bad in (-0.5, 2.5, "hot"):
            resp = admin_client.post(
                "/api/v1/prompts",
                json={
                    "title": "Bad Temp",
                    "prompt_body": "Test",
                    "interval_minutes": 60,
                    "model_name": "llama3:8b",
                    "temperature": bad,
                    "is_active": False,
                },
            )
            assert resp.status_code == 400

    def test_update_prompt_temperature_out_of_range(self, admin_client, app):
        prompt_id = admin_client.post(
            "/api/v1/prompts",
            json={
                "title": "Temp Patch",
                "prompt_body": "Test",
                "interval_minutes": 60,
                "model_name": "llama3:8b",
                "is_active": False,
            },
        ).get_json()["data"]["id"]
        resp = admin_client.patch(
            f"/api/v1/prompts/{prompt_id}", json={"temperature": 5}
        )
        assert resp.status_code == 400

    def test_create_prompt_max_active(self, admin_client, app, admin_user):
        with app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            for i in range(10):
                p = PromptConfig(
                    title=f"Prompt {i}",
                    prompt_body="Test",
                    interval_minutes=60,
                    model_name="llama3:8b",
                    is_active=True,
                    created_by_id=admin.id,
                )
                db.session.add(p)
            db.session.commit()

        resp = admin_client.post(
            "/api/v1/prompts",
            json={
                "title": "New Prompt",
                "prompt_body": "Test",
                "interval_minutes": 60,
                "model_name": "llama3:8b",
                "is_active": True,
            },
        )
        assert resp.status_code == 409

    def test_create_prompt_invalid(self, admin_client):
        resp = admin_client.post(
            "/api/v1/prompts",
            json={"title": "Test", "interval_minutes": 60, "model_name": "llama3:8b"},
        )
        assert resp.status_code == 400

    def test_get_prompt_admin(self, admin_client, app, admin_user):
        with app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig(
                title="Test Get",
                prompt_body="Test body",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            prompt_id = prompt.id

        resp = admin_client.get(f"/api/v1/prompts/{prompt_id}")
        assert resp.status_code == 200
        assert resp.get_json()["data"]["title"] == "Test Get"

    def test_update_prompt_admin(self, admin_client, app, admin_user):
        with app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig(
                title="Original",
                prompt_body="Original body",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            prompt_id = prompt.id

        resp = admin_client.patch(
            f"/api/v1/prompts/{prompt_id}",
            json={"title": "Updated", "is_active": False},
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["title"] == "Updated"
        assert resp.get_json()["data"]["is_active"] is False

    def test_run_prompt_now(self, admin_client, app, admin_user):
        with app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig(
                title="Run Now Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            prompt_id = prompt.id

        with patch("app.tasks.ollama_tasks.generate_idea") as mock_generate:
            mock_generate.delay.return_value.id = "fake-job-id"
            resp = admin_client.post(f"/api/v1/prompts/{prompt_id}/run-now")
            assert resp.status_code == 202
            mock_generate.delay.assert_called_once()

    def test_run_prompt_burst(self, admin_client, app, admin_user):
        with app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, PromptRun, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig(
                title="Burst Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            prompt_id = prompt.id

        with patch("app.tasks.ollama_tasks.generate_idea") as mock_generate:
            mock_generate.delay.return_value.id = "fake-job-id"
            resp = admin_client.post(
                f"/api/v1/prompts/{prompt_id}/run-now", json={"count": 5}
            )
            assert resp.status_code == 202
            assert mock_generate.delay.call_count == 5
            assert len(resp.get_json()["data"]["runs"]) == 5

        with app.app_context():
            from app.models import PromptRun

            assert PromptRun.query.filter_by(prompt_config_id=prompt_id).count() == 5

        # Out of range rejected.
        with patch("app.tasks.ollama_tasks.generate_idea"):
            for bad in (0, 6, "many"):
                resp = admin_client.post(
                    f"/api/v1/prompts/{prompt_id}/run-now", json={"count": bad}
                )
                assert resp.status_code == 400

    def test_delete_prompt(self, admin_client, app, admin_user):
        with app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig(
                title="To Delete",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            prompt_id = prompt.id

        resp = admin_client.delete(f"/api/v1/prompts/{prompt_id}")
        assert resp.status_code == 200


class TestOllamaEndpoints:
    def test_list_models_admin(self, admin_client):
        # Route calls list_models_sync (not the async list_models).
        with patch(
            "app.services.ollama_client.OllamaClient.list_models_sync"
        ) as mock_list:
            mock_list.return_value = [
                {"name": "llama3:8b", "size": 4000000000},
                {"name": "mistral:7b", "size": 3000000000},
            ]
            resp = admin_client.get("/api/v1/ollama/models")
            assert resp.status_code == 200
            assert len(resp.get_json()["data"]["models"]) == 2

    def test_list_models_user_forbidden(self, client, auth_user):
        # Convention (AGENTS.md): /ollama/models is @token_required, NOT
        # @admin_required — any authenticated user may list models.
        _email, token = auth_user
        with patch(
            "app.services.ollama_client.OllamaClient.list_models_sync"
        ) as mock_list:
            mock_list.return_value = [{"name": "llama3:8b", "size": 4000000000}]
            resp = client.get(
                "/api/v1/ollama/models", headers={"Authorization": f"Bearer {token}"}
            )
            assert resp.status_code == 200
            assert len(resp.get_json()["data"]["models"]) == 1


class TestIdeaEndpoints:
    def test_list_ideas(self, client, auth_user):
        _email, token = auth_user
        resp = client.get("/api/v1/ideas", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert "ideas" in data
        assert "total" in data

    def test_list_ideas_filter_by_model(self, client, auth_user, app, admin_user):
        """?model= must filter server-side (client only sees one page)."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig(
                title="Model Filter Prompt",
                prompt_body="Test",
                interval_minutes=60,
                model_name="filter-model:1",
                is_active=True,
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            db.session.add(
                Idea(
                    reference_code="IDEA-M1",
                    prompt_title="T",
                    raw_content="c",
                    prompt_config_id=prompt.id,
                )
            )
            db.session.commit()

        resp = client.get(
            "/api/v1/ideas?model=filter-model:1",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        ideas = resp.get_json()["data"]["ideas"]
        assert len(ideas) == 1
        assert ideas[0]["reference_code"] == "IDEA-M1"

        resp = client.get(
            "/api/v1/ideas?model=no-such-model:1",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["ideas"] == []

    def test_list_ideas_with_filters(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea1 = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Content 1",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            idea2 = Idea(
                reference_code="IDEA-0002",
                prompt_title="Test",
                raw_content="Content 2",
                status="SCOPE",
                prompt_config_id=prompt.id,
            )
            db.session.add_all([idea1, idea2])
            db.session.commit()

        resp = client.get(
            "/api/v1/ideas?status=SPARK", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert all(i["status"] == "SPARK" for i in data["ideas"])

    def test_list_ideas_new_statuses(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        """Filter must work for HOLD/DESIGN/BUILD/COMPLETE (UI regression)."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            db.session.add_all(
                [
                    Idea(
                        reference_code="IDEA-H1",
                        prompt_title="T",
                        raw_content="c",
                        status="FREEZE",
                        prompt_config_id=prompt.id,
                    ),
                    Idea(
                        reference_code="IDEA-D1",
                        prompt_title="T",
                        raw_content="c",
                        status="MAP",
                        prompt_config_id=prompt.id,
                    ),
                    Idea(
                        reference_code="IDEA-B1",
                        prompt_title="T",
                        raw_content="c",
                        status="SHIP",
                        prompt_config_id=prompt.id,
                    ),
                    Idea(
                        reference_code="IDEA-C1",
                        prompt_title="T",
                        raw_content="c",
                        status="ARCHIVE",
                        prompt_config_id=prompt.id,
                    ),
                ]
            )
            db.session.commit()

        for status, ref in [
            ("FREEZE", "IDEA-H1"),
            ("MAP", "IDEA-D1"),
            ("SHIP", "IDEA-B1"),
            ("ARCHIVE", "IDEA-C1"),
        ]:
            resp = client.get(
                f"/api/v1/ideas?status={status}",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200
            ideas = resp.get_json()["data"]["ideas"]
            assert [i["reference_code"] for i in ideas] == [ref]

    def test_design_status_filter_and_update(
        self, client, auth_user, admin_client, app, admin_user, admin_prompt
    ):
        """MAP status filters and updates end to end."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-DES1",
                prompt_title="T",
                raw_content="c",
                status="SCOPE",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}/status", json={"status": "MAP"}
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["status"] == "MAP"

        resp = client.get(
            "/api/v1/ideas?status=MAP", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200
        assert [i["reference_code"] for i in resp.get_json()["data"]["ideas"]] == [
            "IDEA-DES1"
        ]

    def test_list_ideas_search(self, client, auth_user, app, admin_user, admin_prompt):
        """?search= must filter server-side (ref, title, content)."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            db.session.add_all(
                [
                    Idea(
                        reference_code="IDEA-S1",
                        prompt_title="Meal planner",
                        raw_content="Plan weekly meals",
                        prompt_config_id=prompt.id,
                    ),
                    Idea(
                        reference_code="IDEA-S2",
                        prompt_title="Fitness app",
                        raw_content="Track workouts",
                        prompt_config_id=prompt.id,
                    ),
                ]
            )
            db.session.commit()

        resp = client.get(
            "/api/v1/ideas?search=meal", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200
        assert [i["reference_code"] for i in resp.get_json()["data"]["ideas"]] == [
            "IDEA-S1"
        ]

        resp = client.get(
            "/api/v1/ideas?search=IDEA-S2", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200
        assert [i["reference_code"] for i in resp.get_json()["data"]["ideas"]] == [
            "IDEA-S2"
        ]

        resp = client.get(
            "/api/v1/ideas?search=no-such-idea-xyz",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["ideas"] == []

    def test_list_ideas_sort_oldest_first(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        """?sort_by=-created_at must return oldest first."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            db.session.add_all(
                [
                    Idea(
                        reference_code="IDEA-O1",
                        prompt_title="T",
                        raw_content="c",
                        prompt_config_id=prompt.id,
                    ),
                    Idea(
                        reference_code="IDEA-O2",
                        prompt_title="T",
                        raw_content="c",
                        prompt_config_id=prompt.id,
                    ),
                ]
            )
            db.session.commit()

        resp = client.get(
            "/api/v1/ideas?sort_by=-created_at",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        refs = [i["reference_code"] for i in resp.get_json()["data"]["ideas"]]
        assert refs == ["IDEA-O1", "IDEA-O2"]

    def test_list_ideas_pagination_contract(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        """Server pagination contract the /ideas UI relies on: page/limit
        slices rows while total/pages describe the full filtered set."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            db.session.add_all(
                [
                    Idea(
                        reference_code=f"IDEA-P{i:02d}",
                        prompt_title="T",
                        raw_content="c",
                        prompt_config_id=prompt.id,
                    )
                    for i in range(12)
                ]
            )
            db.session.commit()

        resp = client.get(
            "/api/v1/ideas?page=1&limit=10",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert len(data["ideas"]) == 10
        assert data["total"] == 12
        assert data["pages"] == 2

        resp = client.get(
            "/api/v1/ideas?page=2&limit=10",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert len(data["ideas"]) == 2
        assert data["total"] == 12

    def test_list_ideas_includes_counts(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        """List/detail payloads must carry comments_count + vote breakdown
        (UI regression: columns rendered empty when the field was missing)."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test content",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Nice"},
            headers={"Authorization": f"Bearer {token}"},
        )

        resp = client.get("/api/v1/ideas", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        row = resp.get_json()["data"]["ideas"][0]
        assert row["comments_count"] == 1
        assert row["upvotes_count"] == 0
        assert row["downvotes_count"] == 0
        assert row["net_votes"] == 0

        resp = client.get(
            f"/api/v1/ideas/{idea_id}", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["idea"]["comments_count"] == 1

    def test_list_ideas_actions_run_includes_all_types(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        """List rows must expose every completed action type (UI regression:
        chips only showed the five hardcoded actions)."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import (
                ActionType,
                Idea,
                PromptConfig,
                SecondaryActionResult,
                User,
            )

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test content",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            for action in (
                ActionType.FIVE_FORCES,
                ActionType.COMPETITORS,
                ActionType.PESTEL,
                ActionType.VRIO,
                ActionType.GTM_STRATEGY,
            ):
                db.session.add(
                    SecondaryActionResult(
                        idea_id=idea.id,
                        action_type=action,
                        model_used="m",
                        result_data={},
                    )
                )
            db.session.commit()

        resp = client.get("/api/v1/ideas", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        row = resp.get_json()["data"]["ideas"][0]
        assert set(row["actions_run"]) == {
            "FIVE_FORCES",
            "COMPETITORS",
            "PESTEL",
            "VRIO",
            "GTM_STRATEGY",
        }

    def test_comments_count_soft_delete(self, client, app, admin_user, admin_prompt):
        """Deleting (soft) a top-level comment decrements the count;
        replies never affect it (matches listener semantics)."""
        reg = client.post(
            "/api/v1/register",
            json={"email": "counter@test.com", "password": "password123"},
        )
        token = reg.get_json()["data"]["access_token"]
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test content",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        def count():
            r = client.get(
                "/api/v1/ideas", headers={"Authorization": f"Bearer {token}"}
            )
            assert r.status_code == 200
            return r.get_json()["data"]["ideas"][0]["comments_count"]

        r1 = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Top"},
            headers={"Authorization": f"Bearer {token}"},
        )
        top_id = r1.get_json()["data"]["comment"]["id"]
        assert count() == 1

        client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Reply", "parent_id": top_id},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert count() == 1

        client.delete(
            f"/api/v1/comments/{top_id}", headers={"Authorization": f"Bearer {token}"}
        )
        assert count() == 0

    def test_bulk_status_update_to_scope(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """Bulk status change to a new-enum value must succeed end to end
        (UI regression: 'Failed to bulk update status')."""
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            db.session.add_all(
                [
                    Idea(
                        reference_code="IDEA-B1",
                        prompt_title="T",
                        raw_content="c",
                        status="SPARK",
                        prompt_config_id=prompt.id,
                    ),
                    Idea(
                        reference_code="IDEA-B2",
                        prompt_title="T",
                        raw_content="c",
                        status="SPARK",
                        prompt_config_id=prompt.id,
                    ),
                ]
            )
            db.session.commit()
            ids = [
                str(i.id)
                for i in Idea.query.filter(
                    Idea.reference_code.in_(["IDEA-B1", "IDEA-B2"])
                ).all()
            ]

        resp = admin_client.patch(
            "/api/v1/ideas/bulk-status", json={"idea_ids": ids, "status": "SCOPE"}
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["updated_count"] == 2
        assert data["status"] == "SCOPE"

        with app.app_context():
            from app.models import Idea

            statuses = {
                i.status.value
                for i in Idea.query.filter(
                    Idea.reference_code.in_(["IDEA-B1", "IDEA-B2"])
                ).all()
            }
            assert statuses == {"SCOPE"}

    def test_get_idea_detail(self, client, auth_user, app, admin_user, admin_prompt):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test content",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = client.get(
            f"/api/v1/ideas/{idea_id}", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["idea"]["reference_code"] == "IDEA-0001"
        # The detail payload must carry the viewer's vote (1/-1/null), never
        # their user id: the Flutter client parses user_vote as a number and
        # a UUID string crashes the detail page.
        assert data["idea"].get("user_vote") in (None, 1, -1)

        voted = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert voted.status_code == 200
        detail = client.get(
            f"/api/v1/ideas/{idea_id}", headers={"Authorization": f"Bearer {token}"}
        ).get_json()["data"]
        assert detail["idea"]["user_vote"] == 1

    def test_update_idea_status_admin(
        self, admin_client, app, admin_user, admin_prompt
    ):
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}/status", json={"status": "SCOPE"}
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["status"] == "SCOPE"

    def test_update_idea_status_pipeline_walk(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """The V2 pipeline walks end to end: SPARK → SCOPE → MAP → SHIP → SCALE → ARCHIVE."""
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        for status in ("SCOPE", "MAP", "SHIP", "SCALE", "ARCHIVE"):
            resp = admin_client.patch(
                f"/api/v1/ideas/{idea_id}/status", json={"status": status}
            )
            assert resp.status_code == 200
            assert resp.get_json()["data"]["status"] == status

    def test_retired_development_status_rejected(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """DEVELOPMENT was retired from the pipeline: single + bulk updates
        must reject it as invalid."""
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}/status", json={"status": "DEVELOPMENT"}
        )
        assert resp.status_code == 400

        resp = admin_client.patch(
            "/api/v1/ideas/bulk-status",
            json={"idea_ids": [str(idea_id)], "status": "DEVELOPMENT"},
        )
        assert resp.status_code == 400

    def test_update_idea_status_user_forbidden(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = client.patch(
            f"/api/v1/ideas/{idea_id}/status",
            json={"status": "SCOPE"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403

    def test_vote_idea(self, client, auth_user, app, admin_user, admin_prompt):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        # Upvote
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["net_votes"] == 1
        assert resp.get_json()["data"]["current_user_vote"] == 1

        # Downvote (flip)
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": -1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["net_votes"] == -1
        assert resp.get_json()["data"]["current_user_vote"] == -1

        # Remove vote (same direction)
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": -1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["net_votes"] == 0

    def test_vote_response_includes_breakdown(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        """Vote response must carry up/down counts so the UI refreshes the
        breakdown without reload (UI regression: stale counts)."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["upvotes_count"] == 1
        assert data["downvotes_count"] == 0
        assert data["net_votes"] == 1

        reg = client.post(
            "/api/v1/register",
            json={"email": "voter2@test.com", "password": "password123"},
        )
        token2 = reg.get_json()["data"]["access_token"]
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": -1},
            headers={"Authorization": f"Bearer {token2}"},
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["upvotes_count"] == 1
        assert data["downvotes_count"] == 1
        assert data["net_votes"] == 0

    def test_vote_persists_and_toggles(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        """TEST.019: Vote buttons must persist color and count across multiple
        votes. Upvote/downvote/toggle-off must all update net_votes and
        current_user_vote correctly, without the count resetting on the
        second vote."""
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-VOTE1",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        # 1. Upvote: count goes to 1, user_vote = 1
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()["data"]
        assert data["net_votes"] == 1, f"Expected net_votes=1, got {data}"
        assert (
            data["current_user_vote"] == 1
        ), f"Expected current_user_vote=1, got {data}"
        assert data["upvotes_count"] == 1
        assert data["downvotes_count"] == 0

        # 2. Flip to downvote: count goes to -1, user_vote = -1
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": -1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()["data"]
        assert data["net_votes"] == -1, f"Expected net_votes=-1, got {data}"
        assert (
            data["current_user_vote"] == -1
        ), f"Expected current_user_vote=-1, got {data}"
        assert data["upvotes_count"] == 0
        assert data["downvotes_count"] == 1

        # 3. Toggle off (same direction downvote): count goes to 0, user_vote = 0
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": -1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()["data"]
        assert data["net_votes"] == 0, f"Expected net_votes=0, got {data}"
        assert (
            data["current_user_vote"] == 0
        ), f"Expected current_user_vote=0, got {data}"
        assert data["upvotes_count"] == 0
        assert data["downvotes_count"] == 0

        # 4. Upvote again after toggle-off: count goes to 1
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()["data"]
        assert (
            data["net_votes"] == 1
        ), f"Expected net_votes=1 on second upvote, got {data}"
        assert (
            data["current_user_vote"] == 1
        ), f"Expected current_user_vote=1 on second upvote, got {data}"
        assert data["upvotes_count"] == 1
        assert data["downvotes_count"] == 0

        # 5. Downvote from another user
        reg = client.post(
            "/api/v1/register",
            json={"email": "voter2@test.com", "password": "password123"},
        )
        token2 = reg.get_json()["data"]["access_token"]
        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": -1},
            headers={"Authorization": f"Bearer {token2}"},
        )
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()["data"]
        # User1 upvote (+1) + User2 downvote (-1) = net 0
        assert (
            data["net_votes"] == 0
        ), f"Expected net_votes=0 with two voters, got {data}"
        assert data["upvotes_count"] == 1
        assert data["downvotes_count"] == 1

    def test_vote_invalid_direction(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/vote",
            json={"direction": 0},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 400


class TestActionEndpoints:
    def test_run_action_admin(self, admin_client, app, admin_user, admin_prompt):
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test content for action",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        with patch("app.tasks.ollama_tasks.run_secondary_action") as mock_run:
            mock_run.delay.return_value.id = "fake-action-job-id"
            resp = admin_client.post(
                f"/api/v1/ideas/{idea_id}/actions",
                json={"action_type": "REFINE", "confirm": True},
            )
            assert resp.status_code == 202
            mock_run.delay.assert_called_once()

    def test_run_action_five_forces(self, admin_client, app, admin_user, admin_prompt):
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-FF1",
                prompt_title="Test",
                raw_content="Test content for five forces",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        with patch("app.tasks.ollama_tasks.run_secondary_action") as mock_run:
            mock_run.delay.return_value.id = "fake-forces-job-id"
            resp = admin_client.post(
                f"/api/v1/ideas/{idea_id}/actions", json={"action_type": "FIVE_FORCES"}
            )
            assert resp.status_code == 202
            mock_run.delay.assert_called_once()

    def test_run_action_pestel(self, admin_client, app, admin_user, admin_prompt):
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-PE1",
                prompt_title="Test",
                raw_content="Test content for pestel",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        with patch("app.tasks.ollama_tasks.run_secondary_action") as mock_run:
            mock_run.delay.return_value.id = "fake-pestel-job-id"
            resp = admin_client.post(
                f"/api/v1/ideas/{idea_id}/actions", json={"action_type": "PESTEL"}
            )
            assert resp.status_code == 202
            mock_run.delay.assert_called_once()

    def test_run_action_prd_doc_with_answers(
        self, admin_client, app, admin_user, admin_prompt
    ):
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-PRD1",
                prompt_title="Test",
                raw_content="Test content for prd",
                status="MAP",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        with patch("app.tasks.ollama_tasks.run_secondary_action") as mock_run:
            mock_run.delay.return_value.id = "fake-prd-job-id"
            resp = admin_client.post(
                f"/api/v1/ideas/{idea_id}/actions",
                json={
                    "action_type": "PRD_DOC",
                    "answers": ["Freemium, $9/mo"],
                    "confirm": True,
                },
            )
            assert resp.status_code == 202
            _, kwargs = mock_run.delay.call_args
            assert kwargs["extra_context"] == {"answers": ["Freemium, $9/mo"]}

    def test_run_action_prd_rerun_replaces(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """PRD reruns no longer delete history: the route enqueues and the
        task appends a new version (superseding, not replacing)."""
        with app.app_context():
            from app.extensions import db
            from app.models import (
                ActionType,
                Idea,
                PromptConfig,
                SecondaryActionResult,
                User,
            )

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-PRD2",
                prompt_title="Test",
                raw_content="Test content for prd rerun",
                status="MAP",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type=ActionType.PRD_DOC,
                    model_used="test",
                    result_data={"executive_summary": "old"},
                )
            )
            db.session.commit()
            idea_id = idea.id

        with patch("app.tasks.ollama_tasks.run_secondary_action") as mock_run:
            mock_run.delay.return_value.id = "fake-prd-job-id-2"
            resp = admin_client.post(
                f"/api/v1/ideas/{idea_id}/actions",
                json={
                    "action_type": "PRD_DOC",
                    "confirm": True,
                },
            )
            assert resp.status_code == 202

        with app.app_context():
            from app.models import SecondaryActionResult

            # History preserved: the pre-existing v1 row is untouched by enqueue.
            assert (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea_id, action_type="PRD_DOC"
                ).count()
                == 1
            )

    def test_run_action_bad_answers_rejected(
        self, admin_client, app, admin_user, admin_prompt
    ):
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-PRD3",
                prompt_title="Test",
                raw_content="Test content",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        with patch("app.tasks.ollama_tasks.run_secondary_action") as mock_run:
            resp = admin_client.post(
                f"/api/v1/ideas/{idea_id}/actions",
                json={
                    "action_type": "PRD_DOC",
                    "answers": "not-a-list",
                    "confirm": True,
                },
            )
            assert resp.status_code == 400
            mock_run.delay.assert_not_called()

    def test_run_action_prd_user_forbidden(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-PRD4",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/actions",
            json={"action_type": "PRD_DOC"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403

    def test_run_action_user_forbidden(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/actions",
            json={"action_type": "REFINE"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403

    def test_get_actions(self, client, auth_user, app, admin_user, admin_prompt):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import (
                ActionType,
                Idea,
                PromptConfig,
                SecondaryActionResult,
                User,
            )

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()

            action = SecondaryActionResult(
                idea_id=idea.id,
                action_type=ActionType.REFINE,
                model_used="llama3:8b",
                result_data={"elevator_pitch": "Test pitch"},
            )
            db.session.add(action)
            db.session.commit()
            idea_id = idea.id

        resp = client.get(
            f"/api/v1/ideas/{idea_id}/actions",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert len(resp.get_json()["data"]["results"]) == 1

    def _make_design_idea(self, app, ref="IDEA-DOC1", status="MAP"):
        from app.extensions import db
        from app.models import Idea, PromptConfig, User

        admin = User.query.filter_by(email="admin@test.com").first()
        prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
        idea = Idea(
            reference_code=ref,
            prompt_title="Test",
            raw_content="Test content",
            status=status,
            prompt_config_id=prompt.id,
        )
        db.session.add(idea)
        db.session.commit()
        return idea.id

    def test_doc_action_gating(self, admin_client, app, admin_user, admin_prompt):
        """V2 stage gates: PRD needs Scope+, DESIGN_DOC needs Map + a PRD."""
        from unittest.mock import MagicMock
        from unittest.mock import patch as _patch

        with app.app_context():
            new_id = self._make_design_idea(app, ref="IDEA-G1", status="SPARK")
            design_id = self._make_design_idea(app, ref="IDEA-G2", status="MAP")

        resp = admin_client.post(
            f"/api/v1/ideas/{new_id}/actions",
            json={"action_type": "PRD_DOC", "confirm": True},
        )
        assert resp.status_code == 400

        resp = admin_client.post(
            f"/api/v1/ideas/{design_id}/actions",
            json={"action_type": "DESIGN_DOC", "confirm": True},
        )
        assert resp.status_code == 400

        job = MagicMock()
        job.id = "job-gating"
        with _patch("app.tasks.ollama_tasks.run_secondary_action") as mock_task:
            mock_task.delay.return_value = job
            resp = admin_client.post(
                f"/api/v1/ideas/{design_id}/actions",
                json={"action_type": "PRD_DOC", "confirm": True},
            )
        assert resp.status_code == 202

    def test_design_doc_allowed_with_prd(
        self, admin_client, app, admin_user, admin_prompt
    ):
        from unittest.mock import MagicMock
        from unittest.mock import patch as _patch

        from app.extensions import db
        from app.models import ActionType, SecondaryActionResult

        with app.app_context():
            design_id = self._make_design_idea(app, ref="IDEA-G3", status="MAP")
            db.session.add(
                SecondaryActionResult(
                    idea_id=design_id,
                    action_type=ActionType.PRD_DOC,
                    model_used="m",
                    result_data={},
                )
            )
            db.session.commit()

        job = MagicMock()
        job.id = "job-design"
        with _patch("app.tasks.ollama_tasks.run_secondary_action") as mock_task:
            mock_task.delay.return_value = job
            resp = admin_client.post(
                f"/api/v1/ideas/{design_id}/actions",
                json={"action_type": "DESIGN_DOC", "confirm": True},
            )
        assert resp.status_code == 202

    def test_doc_comment_thread_isolation(self, client, app, admin_user, admin_prompt):
        """Doc threads are scoped per result; idea thread untouched."""
        token = (
            self._auth(client, "docuser@test.com") if hasattr(self, "_auth") else None
        )
        if token is None:
            reg = client.post(
                "/api/v1/register",
                json={"email": "docuser@test.com", "password": "password123"},
            )
            token = reg.get_json()["data"]["access_token"]
        from app.extensions import db
        from app.models import ActionType, SecondaryActionResult

        with app.app_context():
            design_id = self._make_design_idea(app, ref="IDEA-G4", status="MAP")
            db.session.add(
                SecondaryActionResult(
                    idea_id=design_id,
                    action_type=ActionType.PRD_DOC,
                    model_used="m",
                    result_data={},
                )
            )
            db.session.commit()
            res = SecondaryActionResult.query.filter_by(idea_id=design_id).first()
            result_id = res.id

        headers = {"Authorization": f"Bearer {token}"}
        r1 = client.post(
            f"/api/v1/actions/{result_id}/comments",
            json={"body": "Doc note"},
            headers=headers,
        )
        assert r1.status_code == 201
        r2 = client.post(
            f"/api/v1/ideas/{design_id}/comments",
            json={"body": "Idea note"},
            headers=headers,
        )
        assert r2.status_code == 201

        doc = client.get(f"/api/v1/actions/{result_id}/comments", headers=headers)
        assert [c["body"] for c in doc.get_json()["data"]["comments"]] == ["Doc note"]
        idea = client.get(f"/api/v1/ideas/{design_id}/comments", headers=headers)
        assert [c["body"] for c in idea.get_json()["data"]["comments"]] == ["Idea note"]

    def test_edit_action_creates_version(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """Manual edit stores a new version; history preserved."""
        from app.extensions import db
        from app.models import ActionType, SecondaryActionResult

        with app.app_context():
            design_id = self._make_design_idea(app, ref="IDEA-G5", status="MAP")
            db.session.add(
                SecondaryActionResult(
                    idea_id=design_id,
                    action_type=ActionType.PRD_DOC,
                    model_used="m",
                    result_data={
                        "executive_summary": "Original summary text here yes.",
                        "user_personas": "Personas text here yes indeed.",
                        "product_scope": "Scope text here yes indeed.",
                        "functional_requirements": "Functional text here yes indeed.",
                        "non_functional_requirements": "NFR text here yes indeed.",
                        "ux_guidelines": "UX text here yes indeed.",
                        "assumptions_risks": "Risks text here yes indeed.",
                    },
                )
            )
            db.session.commit()
            res = SecondaryActionResult.query.filter_by(idea_id=design_id).first()
            result_id = res.id

        edited = {
            "executive_summary": "Edited summary text here yes.",
            "user_personas": "Personas text here yes indeed.",
            "product_scope": "Scope text here yes indeed.",
            "functional_requirements": "Functional text here yes indeed.",
            "non_functional_requirements": "NFR text here yes indeed.",
            "ux_guidelines": "UX text here yes indeed.",
            "assumptions_risks": "Risks text here yes indeed.",
        }
        resp = admin_client.patch(
            f"/api/v1/actions/{result_id}", json={"result_data": edited}
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["version"] == 2

        with app.app_context():
            rows = (
                SecondaryActionResult.query.filter_by(idea_id=design_id)
                .order_by(SecondaryActionResult.version)
                .all()
            )
            assert [r.version for r in rows] == [1, 2]
            assert [r.is_current for r in rows] == [False, True]
            assert rows[1].edited_by_id is not None


class TestAdminEndpoints:
    def test_get_stats_admin(self, admin_client):
        resp = admin_client.get("/api/v1/admin/stats")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert "users" in data
        assert "ideas" in data
        assert "prompts" in data

    def test_prompts_health_flags(self, admin_client, app, admin_user):
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, IdeaStatus, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            bad = PromptConfig(
                title="Bad Prompt",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                created_by_id=admin.id,
            )
            db.session.add(bad)
            db.session.commit()
            for i in range(3):
                db.session.add(
                    Idea(
                        reference_code=f"IDEA-H{i}",
                        prompt_title="T",
                        raw_content="c",
                        status="DROP",
                        prompt_config_id=bad.id,
                    )
                )
            db.session.add(
                PromptConfig(
                    title="Starved Prompt",
                    prompt_body="Test",
                    interval_minutes=60,
                    model_name="llama3:8b",
                    is_active=True,
                    created_by_id=admin.id,
                )
            )
            db.session.commit()

        resp = admin_client.get("/api/v1/admin/prompts/health")
        assert resp.status_code == 200
        rows = {p["title"]: p for p in resp.get_json()["data"]["prompts"]}
        assert {c["code"] for c in rows["Bad Prompt"]["flags"]} == {"HIGH_DISCARD"}
        assert rows["Bad Prompt"]["discard_pct"] == 100
        assert {c["code"] for c in rows["Starved Prompt"]["flags"]} == {"STARVED"}
        flag = rows["Bad Prompt"]["flags"][0]
        assert flag["edit"].startswith("/prompts?edit=")
        assert flag["ideas"].startswith("/ideas?prompt=")

    def test_get_stats_user_forbidden(self, client, auth_user):
        _email, token = auth_user
        resp = client.get(
            "/api/v1/admin/stats", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 403

    def test_admin_settings_api_admin(self, admin_client):
        """Settings remain available to admins after the Jinja page removal."""
        resp = admin_client.get("/api/v1/admin/settings")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert {
            "platform",
            "location",
            "ai_connections",
            "builds",
            "account",
        } <= set(data)

    def test_admin_settings_api_user_forbidden(self, client, auth_user):
        _email, token = auth_user
        resp = client.get(
            "/api/v1/admin/settings",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403

    def test_admin_settings_api_anonymous(self, client):
        resp = client.get("/api/v1/admin/settings")
        assert resp.status_code == 401

    def test_discovery_endpoint(self, admin_client, client, auth_user):
        resp = admin_client.get("/api/v1/discovery")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert "skills" in data and "guidelines" in data

        _email, token = auth_user
        resp = client.get(
            "/api/v1/discovery", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 403

    def test_activity_stats_with_idea_runs(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """Activity stats must load when runs reference ideas (UI regression:
        'Couldn't load activity data' — full-row idea fetch failed)."""
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, PromptRun, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test content",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            db.session.add(
                PromptRun(
                    prompt_config_id=prompt.id,
                    action_type="REFINE",
                    triggered_by="manual",
                    idea_id=idea.id,
                )
            )
            db.session.commit()

        resp = admin_client.get("/api/v1/admin/activity/stats")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert len(data["recent_runs"]) >= 1
        assert any(r.get("idea_reference") == "IDEA-0001" for r in data["recent_runs"])

    def test_activity_stats_prompt_run_health(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """Per-prompt success/failed run counts for the green/red UI."""
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, PromptRun, PromptRunStatus, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            idea = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="Test content",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            db.session.add_all(
                [
                    PromptRun(
                        prompt_config_id=prompt.id,
                        triggered_by="manual",
                        status=PromptRunStatus.SUCCESS,
                    ),
                    PromptRun(
                        prompt_config_id=prompt.id,
                        triggered_by="manual",
                        status=PromptRunStatus.FAILED,
                    ),
                    PromptRun(
                        action_type="REFINE",
                        triggered_by="manual",
                        idea_id=idea.id,
                        status=PromptRunStatus.SUCCESS,
                    ),
                ]
            )
            db.session.commit()

        resp = admin_client.get("/api/v1/admin/activity/stats")
        assert resp.status_code == 200
        prompts = resp.get_json()["data"]["popularity"]["prompts"]
        row = next(p for p in prompts if p["title"] == "Fixture Prompt")
        assert row["runs_success"] == 2
        assert row["runs_failed"] == 1

    def test_activity_stats_runs_pagination(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """Server pagination contract the activity UI relies on."""
        with app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, PromptRun, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()

            db.session.add_all(
                [
                    PromptRun(prompt_config_id=prompt.id, triggered_by="manual")
                    for _ in range(3)
                ]
            )
            db.session.commit()

        resp = admin_client.get("/api/v1/admin/activity/stats?page=1&limit=2")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert len(data["recent_runs"]) == 2
        assert data["recent_runs_pagination"]["page"] == 1
        assert data["recent_runs_pagination"]["total"] == 3

        resp = admin_client.get("/api/v1/admin/activity/stats?page=2&limit=2")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert len(data["recent_runs"]) == 1

    def test_prompt_stats_dashboard(self, admin_client, app, admin_user, admin_prompt):
        """Per-prompt dashboard aggregates direct runs and follow-ups."""
        with app.app_context():
            from datetime import datetime, timezone

            from app.extensions import db
            from app.models import Idea, PromptConfig, PromptRun, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
            now = datetime.now(timezone.utc)

            idea = Idea(
                reference_code="IDEA-9001",
                prompt_title="Dashboard idea",
                raw_content="Test content",
                status="SCOPE",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            db.session.add_all(
                [
                    PromptRun(
                        prompt_config_id=prompt.id,
                        status="SUCCESS",
                        provider="openai",
                        model="gpt-4o",
                        duration_seconds=12.5,
                        created_at=now,
                    ),
                    # Follow-up action: linked through the idea, not the prompt.
                    PromptRun(
                        action_type="REFINE",
                        idea_id=idea.id,
                        status="FAILED",
                        provider="openai",
                        model="gpt-4o",
                        error="request timed out",
                        created_at=now,
                    ),
                ]
            )
            db.session.commit()
            prompt_id = str(prompt.id)

        resp = admin_client.get(f"/api/v1/admin/prompts/{prompt_id}/stats?days=30")
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()["data"]

        assert data["prompt"]["id"] == prompt_id
        assert data["ideas"]["by_status"]["SCOPE"] == 1
        assert data["runs"]["total"] == 2
        assert data["runs"]["in_window"] == 2
        assert data["runs"]["by_status"]["SUCCESS"] == 1
        assert data["runs"]["by_status"]["FAILED"] == 1
        assert data["runs"]["success_rate"] == 0.5
        assert data["runs"]["avg_seconds"] == 12.5
        assert data["runs"]["last_error"]["error_category"] == "timeout"
        assert data["by_model"][0]["model"] == "gpt-4o"
        assert data["by_model"][0]["avg_seconds"] == 12.5
        assert len(data["daily"]) == 14
        assert {r["status"] for r in data["recent_runs"]} == {"SUCCESS", "FAILED"}

    def test_prompt_stats_unknown_prompt_404(self, admin_client):
        resp = admin_client.get(
            "/api/v1/admin/prompts/00000000-0000-0000-0000-000000000000/stats"
        )
        assert resp.status_code == 404

    def test_activity_stats_prompt_id_filter(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """Exact prompt filter powers the dashboard's 'all runs' link."""
        with app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, PromptRun, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
            db.session.add_all(
                [
                    PromptRun(prompt_config_id=prompt.id, triggered_by="manual"),
                    PromptRun(triggered_by="manual"),
                ]
            )
            db.session.commit()
            prompt_id = str(prompt.id)

        resp = admin_client.get(f"/api/v1/admin/activity/stats?prompt_id={prompt_id}")
        assert resp.status_code == 200
        runs = resp.get_json()["data"]["recent_runs"]
        assert len(runs) == 1
        assert runs[0]["prompt_config_id"] == prompt_id

    def test_activity_stats_idea_number_filter(
        self, admin_client, app, admin_user, admin_prompt
    ):
        """REQ.036: Recent Runs can be filtered by idea number."""
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, PromptRun, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
            idea1 = Idea(
                reference_code="IDEA-1001",
                prompt_title="Alpha",
                raw_content="A",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            idea2 = Idea(
                reference_code="IDEA-2002",
                prompt_title="Beta",
                raw_content="B",
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add_all([idea1, idea2])
            db.session.commit()
            db.session.add_all(
                [
                    PromptRun(idea_id=idea1.id, triggered_by="manual"),
                    PromptRun(idea_id=idea2.id, triggered_by="manual"),
                    PromptRun(triggered_by="manual"),
                ]
            )
            db.session.commit()

        resp = admin_client.get("/api/v1/admin/activity/stats?idea_number=1001")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert len(data["recent_runs"]) == 1
        assert data["recent_runs"][0]["idea_reference"] == "IDEA-1001"
        assert data["recent_runs_pagination"]["total"] == 1

        resp = admin_client.get("/api/v1/admin/activity/stats?idea_number=IDEA-2002")
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert [r["idea_reference"] for r in data["recent_runs"]] == ["IDEA-2002"]


class TestHealthEndpoints:
    def test_health_ok(self, client):
        with (
            patch("app.routes.health.check_database", return_value=True),
            patch("app.routes.health.check_redis", return_value=True),
            patch("app.routes.health.check_scheduler", return_value=True),
        ):
            resp = client.get("/api/health")
            assert resp.status_code == 200
            assert resp.get_json()["data"]["status"] == "healthy"

    def test_unknown_route_404(self, client):
        resp = client.get("/api/nonexistent")
        assert resp.status_code == 404


class TestCommentEndpoints:
    def _make_idea(self, app, ref="IDEA-C1"):
        from app.extensions import db
        from app.models import Idea, PromptConfig, User

        admin = User.query.filter_by(email="admin@test.com").first()
        prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
        idea = Idea(
            reference_code=ref,
            prompt_title="Test",
            raw_content="Test content",
            status="SPARK",
            prompt_config_id=prompt.id,
        )
        db.session.add(idea)
        db.session.commit()
        return idea.id

    def _auth(self, client, email):
        reg = client.post(
            "/api/v1/register", json={"email": email, "password": "password123"}
        )
        assert reg.status_code == 201
        return reg.get_json()["data"]["access_token"]

    def test_post_and_list_thread(self, client, app, admin_user, admin_prompt):
        token = self._auth(client, "commenter@test.com")
        with app.app_context():
            idea_id = self._make_idea(app)

        r1 = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Top level"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r1.status_code == 201
        top_id = r1.get_json()["data"]["comment"]["id"]

        r2 = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "A reply", "parent_id": top_id},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r2.status_code == 201

        resp = client.get(
            f"/api/v1/ideas/{idea_id}/comments",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        tree = resp.get_json()["data"]["comments"]
        assert len(tree) == 1
        assert tree[0]["body"] == "Top level"
        assert tree[0]["author"] == "commenter@test.com"
        assert len(tree[0]["replies"]) == 1
        assert tree[0]["replies"][0]["body"] == "A reply"

    def test_parent_must_belong_to_same_idea(
        self, client, app, admin_user, admin_prompt
    ):
        token = self._auth(client, "otheridea@test.com")
        with app.app_context():
            idea_a = self._make_idea(app, ref="IDEA-CA")
            idea_b = self._make_idea(app, ref="IDEA-CB")

        r1 = client.post(
            f"/api/v1/ideas/{idea_a}/comments",
            json={"body": "On A"},
            headers={"Authorization": f"Bearer {token}"},
        )
        other_parent = r1.get_json()["data"]["comment"]["id"]

        resp = client.post(
            f"/api/v1/ideas/{idea_b}/comments",
            json={"body": "Sneaky", "parent_id": other_parent},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 400

    def test_validation(self, client, app, admin_user, admin_prompt):
        token = self._auth(client, "valid@test.com")
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-CV")

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "   "},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 400

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "x" * 2001},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 400

    def test_edit_own_comment(self, client, app, admin_user, admin_prompt):
        token = self._auth(client, "editor@test.com")
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-CE")

        cid = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Original"},
            headers={"Authorization": f"Bearer {token}"},
        ).get_json()["data"]["comment"]["id"]

        resp = client.patch(
            f"/api/v1/comments/{cid}",
            json={"body": "Edited"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["comment"]["body"] == "Edited"

    def test_edit_stranger_forbidden_admin_allowed(
        self, client, app, admin_user, admin_prompt, admin_client
    ):
        token = self._auth(client, "stranger@test.com")
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-CS")

        owner_token = self._auth(client, "owner@test.com")
        cid = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Mine"},
            headers={"Authorization": f"Bearer {owner_token}"},
        ).get_json()["data"]["comment"]["id"]

        resp = client.patch(
            f"/api/v1/comments/{cid}",
            json={"body": "Hijacked"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403

        resp = admin_client.patch(f"/api/v1/comments/{cid}", json={"body": "Mod edit"})
        assert resp.status_code == 200
        assert resp.get_json()["data"]["comment"]["body"] == "Mod edit"

    def test_delete_reparents_children(self, client, app, admin_user, admin_prompt):
        token = self._auth(client, "deleter@test.com")
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-CD")

        top = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Parent"},
            headers={"Authorization": f"Bearer {token}"},
        ).get_json()["data"]["comment"]["id"]
        client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Child", "parent_id": top},
            headers={"Authorization": f"Bearer {token}"},
        )

        resp = client.delete(
            f"/api/v1/comments/{top}", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200

        tree = client.get(
            f"/api/v1/ideas/{idea_id}/comments",
            headers={"Authorization": f"Bearer {token}"},
        ).get_json()["data"]["comments"]
        assert len(tree) == 2
        bodies = sorted([c["body"] for c in tree])
        assert bodies == ["Child", "[deleted]"]

    def test_vote_comment_flow(self, client, app, admin_user, admin_prompt):
        token = self._auth(client, "commentvoter@test.com")
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-CV1")

        r = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "To vote on"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 201
        comment_id = r.get_json()["data"]["comment"]["id"]

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/comments/{comment_id}/vote",
            json={"direction": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["comment_id"] == str(comment_id)
        assert data["user_vote"] == 1
        assert data["upvotes_count"] == 1
        assert data["net_votes"] == 1

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/comments/{comment_id}/vote",
            json={"direction": -1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["user_vote"] == -1
        assert data["downvotes_count"] == 1
        assert data["net_votes"] == -1

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/comments/{comment_id}/vote",
            json={"direction": -1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["user_vote"] == 0
        assert data["net_votes"] == 0

    def test_vote_comment_requires_direction(
        self, client, app, admin_user, admin_prompt
    ):
        token = self._auth(client, "commentvoter2@test.com")
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-CV2")

        r = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Body"},
            headers={"Authorization": f"Bearer {token}"},
        )
        comment_id = r.get_json()["data"]["comment"]["id"]

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/comments/{comment_id}/vote",
            json={"direction": 2},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 400

    def test_dashboard_most_commented_includes_vote_fields(
        self, client, app, admin_user, admin_prompt
    ):
        token = self._auth(client, "dashvoter@test.com")
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-CD1")

        r = client.post(
            f"/api/v1/ideas/{idea_id}/comments",
            json={"body": "Dashboard fodder"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 201
        comment_id = r.get_json()["data"]["comment"]["id"]

        resp = client.post(
            f"/api/v1/ideas/{idea_id}/comments/{comment_id}/vote",
            json={"direction": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200

        res = client.get(
            "/api/v1/dashboard", headers={"Authorization": f"Bearer {token}"}
        )
        assert res.status_code == 200
        most = res.get_json()["data"]["most_commented"]
        entry = next((m for m in most if m["id"] == str(idea_id)), None)
        assert entry is not None
        # REQ.126/127: content excerpt rides along for the list format.
        assert entry["summary"] == "Test content"
        latest = entry["latest_comment"]
        assert latest is not None
        assert latest["id"] == str(comment_id)
        assert latest["user_vote"] == 1
        assert latest["upvotes_count"] == 1
        assert latest["downvotes_count"] == 0
        assert latest["net_votes"] == 1

    def test_dashboard_payload_carries_summaries_and_idea_status(
        self, client, app, admin_user, admin_prompt
    ):
        """REQ.126/128: most_voted summary + recent_runs idea_status."""
        token = self._auth(client, "dashfmt@test.com")
        with app.app_context():
            from app.extensions import db
            from app.models import PromptRun

            idea_id = self._make_idea(app, ref="IDEA-DF1")
            db.session.add(
                PromptRun(
                    idea_id=idea_id,
                    prompt_config_id=None,
                    action_type="REFINE",
                    status="SUCCESS",
                    triggered_by="manual",
                )
            )
            db.session.commit()

        res = client.get(
            "/api/v1/dashboard", headers={"Authorization": f"Bearer {token}"}
        )
        assert res.status_code == 200
        data = res.get_json()["data"]
        voted = next(i for i in data["most_voted"] if i["id"] == str(idea_id))
        assert voted["summary"] == "Test content"
        run_entry = next(r for r in data["recent_runs"] if r["idea_id"] == str(idea_id))
        assert run_entry["idea_status"] == "SPARK"
        assert run_entry["idea_reference"] == "IDEA-DF1"


class TestIdeaEditEndpoints:
    def _make_idea(self, app, ref="IDEA-E1"):
        from app.extensions import db
        from app.models import Idea, PromptConfig, User

        admin = User.query.filter_by(email="admin@test.com").first()
        prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
        idea = Idea(
            reference_code=ref,
            prompt_title="Original title",
            raw_content="Original body",
            status="SPARK",
            prompt_config_id=prompt.id,
        )
        db.session.add(idea)
        db.session.commit()
        return idea.id

    def test_admin_edit_records_audit(
        self, admin_client, app, admin_user, admin_prompt
    ):
        with app.app_context():
            idea_id = self._make_idea(app)

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}",
            json={
                "prompt_title": "Edited title",
                "raw_content": "Edited body",
            },
        )
        assert resp.status_code == 200

        detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
        assert detail["idea"]["prompt_title"] == "Edited title"
        fields = {e["field"]: e for e in detail["edit_history"]}
        assert set(fields) == {"prompt_title", "raw_content"}
        assert fields["prompt_title"]["old_value"] == "Original title"
        assert fields["prompt_title"]["new_value"] == "Edited title"
        assert "admin@example.com" in fields["prompt_title"]["editor"]

    def test_edit_validation(self, admin_client, app, admin_user, admin_prompt):
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-EV")

        resp = admin_client.patch(f"/api/v1/ideas/{idea_id}", json={})
        assert resp.status_code == 400

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}", json={"prompt_title": "   "}
        )
        assert resp.status_code == 400

        resp = admin_client.patch(f"/api/v1/ideas/{idea_id}", json={"status": "SPARK"})
        assert resp.status_code == 400

    def test_edit_user_forbidden(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        _email, token = auth_user
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-EF")

        resp = client.patch(
            f"/api/v1/ideas/{idea_id}",
            json={"prompt_title": "Hijacked"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403

    def test_unchanged_fields_no_audit(
        self, admin_client, app, admin_user, admin_prompt
    ):
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-EN")

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}",
            json={
                "prompt_title": "Original title",
            },
        )
        assert resp.status_code == 200
        history = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"][
            "edit_history"
        ]
        assert history == []

    def test_admin_edit_structured_fields(
        self, admin_client, app, admin_user, admin_prompt
    ):
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
            idea = Idea(
                reference_code="IDEA-ES",
                prompt_title="Structured",
                raw_content='{"elevator_pitch": "Old pitch here"}',
                structured_content={
                    "elevator_pitch": "Old pitch here",
                    "target_audience": "Old audience",
                },
                status="SPARK",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}",
            json={
                "structured_content": {
                    "elevator_pitch": "New pitch here",
                    "target_audience": "New audience",
                },
            },
        )
        assert resp.status_code == 200

        detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
        assert (
            detail["idea"]["structured_content"]["elevator_pitch"] == "New pitch here"
        )
        # Display stays in sync through raw_content.
        assert "New pitch here" in detail["idea"]["content"]
        fields = {e["field"]: e for e in detail["edit_history"]}
        assert (
            fields["structured_content.elevator_pitch"]["old_value"] == "Old pitch here"
        )

    def test_edit_structured_validation(
        self, admin_client, app, admin_user, admin_prompt
    ):
        with app.app_context():
            idea_id = self._make_idea(app, ref="IDEA-EW")

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}",
            json={
                "structured_content": "not-an-object",
            },
        )
        assert resp.status_code == 400

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}",
            json={
                "structured_content": {"bogus_field": "x"},
            },
        )
        assert resp.status_code == 400

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}",
            json={
                "structured_content": {"elevator_pitch": "x" * 501},
            },
        )
        assert resp.status_code == 400

        resp = admin_client.patch(
            f"/api/v1/ideas/{idea_id}",
            json={
                "structured_content": {},
            },
        )
        assert resp.status_code == 400

    def test_list_ideas_status_all(
        self, client, auth_user, app, admin_user, admin_prompt
    ):
        _email, token = auth_user
        with app.app_context():
            from app.extensions import db
            from app.models import Idea, IdeaStatus, PromptConfig, User

            admin = User.query.filter_by(email="admin@test.com").first()
            prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
            db.session.add(
                Idea(
                    reference_code="IDEA-ALL1",
                    prompt_title="T",
                    raw_content="c",
                    status="DROP",
                    prompt_config_id=prompt.id,
                )
            )
            db.session.commit()

        resp = client.get(
            "/api/v1/ideas?status=ALL", headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200
        refs = [i["reference_code"] for i in resp.get_json()["data"]["ideas"]]
        assert "IDEA-ALL1" in refs
