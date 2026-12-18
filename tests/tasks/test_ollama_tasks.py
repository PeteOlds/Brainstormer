import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, Mock, patch

import pytest

from app.models import Idea, PromptConfig, SecondaryActionResult, User, UserRole
from app.schemas.ollama_schemas import (
    CompetitorsOutput,
    FeasibilityOutput,
    RefineOutput,
)


class TestGenerationOptions:
    def test_options_from_prompt_with_seed(self, celery_app):
        from types import SimpleNamespace

        from app.tasks.ollama_tasks import _generation_options

        cfg = SimpleNamespace(
            temperature=0.8, top_p=0.95, repeat_penalty=1.2, num_predict=500, seed=42
        )
        assert _generation_options(cfg) == {
            "temperature": 0.8,
            "top_p": 0.95,
            "repeat_penalty": 1.2,
            "num_predict": 500,
            "seed": 42,
        }

    def test_options_defaults_without_seed(self, celery_app):
        from types import SimpleNamespace

        from app.tasks.ollama_tasks import _generation_options

        cfg = SimpleNamespace(
            temperature=None,
            top_p=None,
            repeat_penalty=None,
            num_predict=None,
            seed=None,
        )
        opts = _generation_options(cfg)
        assert opts == {
            "temperature": 0.7,
            "top_p": 0.9,
            "repeat_penalty": 1.1,
            "num_predict": 1000,
        }
        assert "seed" not in opts

    def test_num_ctx_is_opt_in_from_stage_config(self, celery_app):
        from types import SimpleNamespace

        from app.tasks.ollama_tasks import _generation_options

        cfg = SimpleNamespace(
            temperature=0.7,
            top_p=0.9,
            repeat_penalty=1.1,
            num_predict=1000,
            seed=None,
        )
        assert "num_ctx" not in _generation_options(cfg)
        opts = _generation_options(cfg, {"num_ctx": 8192})
        assert opts["num_ctx"] == 8192

    def test_num_ctx_from_prompt_config_is_respected(self, celery_app):
        from types import SimpleNamespace

        from app.tasks.ollama_tasks import _generation_options

        cfg = SimpleNamespace(
            temperature=0.7,
            top_p=0.9,
            repeat_penalty=1.1,
            num_predict=1000,
            seed=None,
            num_ctx=4096,
        )
        assert _generation_options(cfg)["num_ctx"] == 4096


class TestBuildCheckpoints:
    def test_stage_instructions_are_distinct(self):
        from app.tasks.ollama_tasks import build_stage_instruction

        first = build_stage_instruction(1)
        second = build_stage_instruction(2)
        third = build_stage_instruction(3)
        assert "CHECKPOINT 1" in first
        assert "CHECKPOINT 2" in second
        assert "CHECKPOINT 3" in third
        assert len({first, second, third}) == 3

    def test_unknown_stage_defaults_to_first(self):
        from app.tasks.ollama_tasks import build_stage_instruction

        assert build_stage_instruction(9) == build_stage_instruction(1)


class TestPromptMemory:
    def _seed_prompt(self, db, admin_email="admin_mem@test.com"):
        from app.models import PromptConfig, User, UserRole

        admin = User(email=admin_email, role=UserRole.ADMIN)
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()
        prompt = PromptConfig(
            title="Memory",
            prompt_body="Theme",
            interval_minutes=60,
            model_name="llama3:8b",
            created_by_id=admin.id,
        )
        db.session.add(prompt)
        db.session.commit()
        return prompt

    def test_empty_prompt_renders_none_yet(self, celery_app):
        with celery_app.app_context():
            from app.extensions import db
            from app.tasks.ollama_tasks import _prompt_memory

            prompt = self._seed_prompt(db)
            avoid, explore = _prompt_memory(prompt)
            assert avoid == "none yet"
            assert explore == "none yet"

    def test_avoid_lists_recent_explore_skips_discarded(self, celery_app):
        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, IdeaStatus
            from app.tasks.ollama_tasks import _prompt_memory

            prompt = self._seed_prompt(db)
            db.session.add(
                Idea(
                    reference_code="IDEA-M1",
                    prompt_title="T",
                    raw_content="c",
                    structured_content={"elevator_pitch": "Old discarded winner"},
                    status="DROP",
                    net_score=99,
                    prompt_config_id=prompt.id,
                )
            )
            db.session.add(
                Idea(
                    reference_code="IDEA-M2",
                    prompt_title="T",
                    raw_content="c",
                    structured_content={"elevator_pitch": "Fresh contender"},
                    status="SPARK",
                    net_score=3,
                    prompt_config_id=prompt.id,
                )
            )
            db.session.commit()
            avoid, explore = _prompt_memory(prompt)
            assert "IDEA-M1" in avoid and "IDEA-M2" in avoid
            assert "IDEA-M2" in explore
            assert "IDEA-M1" not in explore

    def test_generate_includes_memory_sections(self, celery_app):
        import json
        from unittest.mock import MagicMock, patch

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea
            from app.tasks.ollama_tasks import generate_idea

            prompt = self._seed_prompt(db, admin_email="admin_mem2@test.com")
            db.session.add(
                Idea(
                    reference_code="IDEA-M3",
                    prompt_title="T",
                    raw_content="c",
                    structured_content={"elevator_pitch": "Prior art"},
                    prompt_config_id=prompt.id,
                )
            )
            db.session.commit()
            with patch("app.tasks.ollama_tasks.OllamaClient") as mc:
                m = MagicMock()
                m.generate_sync.return_value = {
                    "response": json.dumps(
                        {
                            "elevator_pitch": "A brand new idea pitch here",
                            "target_audience": "Curious early adopters worldwide",
                            "core_value_proposition": "Something genuinely different daily",
                            "monetization_strategy": "Simple subscription plan",
                        }
                    ),
                    "done": True,
                }
                mc.return_value = m
                generate_idea(str(prompt.id))
                sent = m.generate_sync.call_args.kwargs["prompt"]
            assert "### AVOID" in sent
            assert "IDEA-M3" in sent
            assert "### EXPLORE" in sent


class TestReferenceCode:
    def test_increments_from_highest_code(self, celery_app):
        """Regression: ordering by random-UUID id re-issued IDEA-0005 forever.

        Codes must increment past the highest existing numeric code, and a
        fresh code must never collide with an existing one.
        """
        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User, UserRole
            from app.tasks.ollama_tasks import _generate_reference_code

            admin = User(email="admin_refcode@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            existing = {r[0] for r in db.session.query(Idea.reference_code).all()}
            assert _generate_reference_code() not in existing

            for code in (
                "IDEA-9001",
                "IDEA-9002",
                "IDEA-9003",
                "IDEA-9004",
                "IDEA-9005",
                "IDEA-Z9",
            ):
                db.session.add(
                    Idea(
                        reference_code=code,
                        prompt_title="Test",
                        raw_content="content",
                        prompt_config_id=prompt.id,
                    )
                )
            db.session.commit()

            # Highest numeric code is 9005 (non-numeric IDEA-Z9 skipped).
            for _ in range(5):
                db.session.expire_all()
                assert _generate_reference_code() == "IDEA-9006"

    def test_record_failure_after_poisoned_session(self, celery_app):
        """Regression: UniqueViolation poisoned the session, so mark_failed
        raised PendingRollbackError and the run orphaned as RUNNING."""
        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, PromptRun, User, UserRole
            from app.tasks.ollama_tasks import _record_failure

            admin = User(email="admin_poison@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            db.session.add(
                Idea(
                    reference_code="IDEA-9101",
                    prompt_title="Test",
                    raw_content="content",
                    prompt_config_id=prompt.id,
                )
            )
            db.session.commit()

            run = PromptRun(prompt_config_id=prompt.id, triggered_by="manual")
            run.mark_running()
            db.session.add(run)
            db.session.commit()
            run_id = run.id

            # Poison the session exactly like the duplicate-code flush did.
            from sqlalchemy.exc import IntegrityError

            db.session.add(
                Idea(
                    reference_code="IDEA-9101",
                    prompt_title="Test",
                    raw_content="content",
                    prompt_config_id=prompt.id,
                )
            )
            with pytest.raises(IntegrityError):
                db.session.flush()

            _record_failure(
                str(run_id), "duplicate key value violates unique constraint"
            )

            db.session.expire_all()
            run = PromptRun.query.get(run_id)
            assert run.status.value == "FAILED"
            assert "duplicate key" in run.error


class TestGenerateIdeaTask:
    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_generate_idea_success(self, mock_client_class, celery_app):
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        # Mock successful Ollama response with valid JSON
        mock_client.generate_sync.return_value = {
            "response": json.dumps(
                {
                    "elevator_pitch": "AI-powered inventory management for small retailers",
                    "target_audience": "Small retail businesses",
                    "core_value_proposition": "Automated stock optimization",
                    "monetization_strategy": "SaaS subscription",
                }
            ),
            "done": True,
            "prompt_eval_count": 42,
            "eval_count": 17,
        }

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User, UserRole
            from app.tasks.ollama_tasks import generate_idea

            # Create admin user
            admin = User(email="admin_success@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            # Create prompt config
            prompt = PromptConfig(
                title="Test Prompt",
                prompt_body="Generate a business idea about {{topic}}",
                interval_minutes=1440,
                model_name="llama3:8b",
                temperature=0.7,
                is_active=True,
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            prompt_id = prompt.id

            # Call the task
            generate_idea(str(prompt_id))

            # Verify idea was created
            idea = Idea.query.filter_by(prompt_config_id=prompt.id).first()
            assert idea is not None
            assert idea.reference_code.startswith("IDEA-")
            assert idea.status == "SPARK"
            assert idea.prompt_config_id == prompt.id

            # Verify structured content was parsed (structured_content is db.JSON type, auto-deserialized to dict)
            structured = idea.structured_content  # Already a dict from JSON column type
            assert "elevator_pitch" in structured
            assert "target_audience" in structured

            # Verify prompt config was updated
            # (expire first: the task runs in a nested app context with its
            # own session, so this session holds a stale cached copy.)
            db.session.expire_all()
            prompt = PromptConfig.query.get(prompt.id)
            assert prompt.last_run_at is not None
            assert prompt.next_run_at is not None

            # The admin's prompt_body must reach Ollama (was silently ignored).
            sent_prompt = mock_client.generate_sync.call_args.kwargs["prompt"]
            assert "Generate a business idea about {{topic}}" in sent_prompt
            # Generation params use documented defaults when unset.
            assert mock_client.generate_sync.call_args.kwargs["options"] == {
                "temperature": 0.7,
                "top_p": 0.9,
                "repeat_penalty": 1.1,
                "num_predict": 1000,
            }
            assert mock_client.generate_sync.call_args.kwargs["keep_alive"] == "2h"

            # Local generations now log a spend row with the Ollama token
            # counts (cost stays 0 while the model runs locally).
            from app.models import AISpendLedger

            ledger = (
                AISpendLedger.query.filter_by(provider="ollama")
                .order_by(AISpendLedger.created_at.desc())
                .first()
            )
            assert ledger is not None
            assert ledger.prompt_tokens == 42
            assert ledger.completion_tokens == 17
            assert ledger.cost_cents == 0

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_generate_idea_prompt_not_found(self, mock_client, celery_app):
        with celery_app.app_context():
            from app.tasks.ollama_tasks import generate_idea

            # Call with non-existent prompt ID
            generate_idea("00000000-0000-0000-0000-000000000000")

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_generate_idea_auto_discards_duplicate(self, mock_client_class, celery_app):
        """A generation matching an existing idea (score >= threshold) is
        created DISCARDED and stays silent (no Slack post)."""
        from unittest.mock import patch as _patch

        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.generate_sync.return_value = {
            "response": json.dumps(
                {
                    "elevator_pitch": "Guided night walks through Pakuranga forest",
                    "target_audience": "Local families",
                    "core_value_proposition": "Safe outdoor fun",
                    "monetization_strategy": "Ticket sales",
                }
            ),
            "done": True,
        }

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User, UserRole
            from app.tasks.ollama_tasks import generate_idea

            admin = User(email="admin_dedup@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                slack_channel="#test",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            seed = Idea(
                reference_code="IDEA-0001",
                prompt_title="Test",
                raw_content="seed",
                prompt_config_id=prompt.id,
                embedding=[0.1] * 768,
            )
            db.session.add(seed)
            db.session.commit()

            svc = MagicMock()
            svc.generate_embedding_sync.return_value = [0.1] * 768
            svc.store_embedding.return_value = True
            svc.find_similar_to_embedding.return_value = [(seed, 1.0)]
            with (
                _patch(
                    "app.services.embedding_service.get_embedding_service",
                    return_value=svc,
                ),
                _patch("app.services.slack_service.post_idea") as mock_post,
            ):
                generate_idea(str(prompt.id))

            dup = Idea.query.filter(Idea.reference_code != "IDEA-0001").first()
            assert dup is not None
            assert dup.status.value == "DROP"
            mock_post.assert_not_called()

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_generate_idea_original_posts_and_stays_new(
        self, mock_client_class, celery_app
    ):
        """No match: idea stays NEW and Slack posts as before."""
        from unittest.mock import patch as _patch

        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.generate_sync.return_value = {
            "response": json.dumps(
                {
                    "elevator_pitch": "A brand new idea pitch here",
                    "target_audience": "Curious early adopters worldwide",
                    "core_value_proposition": "Something genuinely different daily",
                    "monetization_strategy": "Simple subscription plan",
                }
            ),
            "done": True,
        }

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User, UserRole
            from app.tasks.ollama_tasks import generate_idea

            admin = User(email="admin_nodedup@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                slack_channel="#test",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            svc = MagicMock()
            svc.generate_embedding_sync.return_value = [0.2] * 768
            svc.store_embedding.return_value = True
            svc.find_similar_to_embedding.return_value = []
            with (
                _patch(
                    "app.services.embedding_service.get_embedding_service",
                    return_value=svc,
                ),
                _patch("app.services.slack_service.post_idea") as mock_post,
            ):
                generate_idea(str(prompt.id))

            idea = Idea.query.filter_by(prompt_config_id=prompt.id).first()
            assert idea.status.value == "SPARK"
            mock_post.assert_called_once()


class TestSecondaryActionRobustness:
    def _seed(self, db, email="admin_sec@test.com", temperature=0.9):
        from app.models import Idea, PromptConfig, User, UserRole

        admin = User(email=email, role=UserRole.ADMIN)
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()
        prompt = PromptConfig(
            title="Sec",
            prompt_body="Test",
            interval_minutes=60,
            model_name="llama3:8b",
            temperature=temperature,
            created_by_id=admin.id,
        )
        db.session.add(prompt)
        db.session.commit()
        idea = Idea(
            reference_code="IDEA-S1",
            prompt_title="Test Prompt",
            raw_content="AI-powered inventory management for small retailers.",
            prompt_config_id=prompt.id,
        )
        db.session.add(idea)
        db.session.commit()
        return idea

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_empty_json_retry_spells_out_required_keys(
        self, mock_client_class, celery_app
    ):
        """BUG.164: an empty {} output must be retried with a key skeleton."""
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            good = _json.dumps(
                {
                    "elevator_pitch": "AI inventory management refined",
                    "target_audience": "Small retail businesses",
                    "core_value_proposition": "Automated stock optimization",
                    "monetization_strategy": "SaaS subscription",
                }
            )
            mock_client.generate_sync.side_effect = [
                {"response": _json.dumps({}), "done": True},
                {"response": good, "done": True},
            ]
            idea = self._seed(db, email="admin_empty@test.com")
            run_secondary_action(str(idea.id), "REFINE")
            assert mock_client.generate_sync.call_count == 2
            retry_prompt = mock_client.generate_sync.call_args_list[1].kwargs["prompt"]
            for key in (
                "elevator_pitch",
                "target_audience",
                "core_value_proposition",
                "monetization_strategy",
            ):
                assert key in retry_prompt

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_empty_json_retry_drops_ollama_json_mode(
        self, mock_client_class, celery_app
    ):
        """BUG.165: gemma3-style `{}` in JSON mode is retried in plain mode."""
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            good = _json.dumps(
                {
                    "elevator_pitch": "AI inventory management refined",
                    "target_audience": "Small retail businesses",
                    "core_value_proposition": "Automated stock optimization",
                    "monetization_strategy": "SaaS subscription",
                }
            )
            mock_client.generate_sync.side_effect = [
                {"response": _json.dumps({}), "done": True},
                {"response": f"```json\n{good}\n```", "done": True},
            ]
            idea = self._seed(db, email="admin_jsonmode@test.com")
            run_secondary_action(str(idea.id), "REFINE")

            assert mock_client.generate_sync.call_count == 2
            first = mock_client.generate_sync.call_args_list[0].kwargs
            second = mock_client.generate_sync.call_args_list[1].kwargs
            assert first.get("format") == "json"
            assert "format" not in second
            assert (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="REFINE", is_current=True
                ).count()
                == 1
            )

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_hosted_model_prefix_without_provider_hints(
        self, mock_client_class, celery_app
    ):
        """Stale-dialog shape: hosted model id, no provider_override.

        Must fail with a plain-language pointer at the provider mismatch,
        not a bare 'not installed' (IDEA-9603 re-run showed why).
        """
        from unittest.mock import MagicMock

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptRun
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.is_model_available.return_value = False
            idea = Idea(
                reference_code="IDEA-PXH",
                prompt_title="t",
                raw_content="prompt-less idea",
            )
            db.session.add(idea)
            db.session.commit()
            run = PromptRun(
                prompt_config_id=None,
                action_type="REFINE",
                idea_id=idea.id,
                triggered_by="manual",
            )
            db.session.add(run)
            db.session.commit()
            run_secondary_action(
                str(idea.id),
                "REFINE",
                model_override="opencode/nemotron-3-ultra-free",
                run_id=str(run.id),
            )
            db.session.expire_all()
            got = db.session.get(PromptRun, run.id)
            assert got.status.value == "FAILED"
            assert "not installed" in (got.error or "")
            assert "provider" in (got.error or "").lower()

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_secondary_runs_cold(self, mock_client_class, celery_app):
        """Analytical actions cap temperature at 0.3 (prompt had 0.9)."""
        import json as _json

        with celery_app.app_context():
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": _json.dumps(
                    {
                        "elevator_pitch": "AI inventory management refined",
                        "target_audience": "Small retail businesses",
                        "core_value_proposition": "Automated stock optimization",
                        "monetization_strategy": "SaaS subscription",
                    }
                ),
                "done": True,
            }
            from app.extensions import db

            idea = self._seed(db)
            run_secondary_action(str(idea.id), "REFINE")
            opts = mock_client.generate_sync.call_args.kwargs["options"]
            assert opts["temperature"] == 0.3

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_secondary_floors_output_tokens(self, mock_client_class, celery_app):
        """Long analytical outputs must not be cut off mid-object (default
        1000 tokens truncates PRD/competitor JSON unrecoverably)."""
        import json as _json

        with celery_app.app_context():
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": _json.dumps(
                    {
                        "elevator_pitch": "AI inventory management refined",
                        "target_audience": "Small retail businesses",
                        "core_value_proposition": "Automated stock optimization",
                        "monetization_strategy": "SaaS subscription",
                    }
                ),
                "done": True,
            }
            from app.extensions import db

            idea = self._seed(db, email="admin_sec8@test.com")
            run_secondary_action(str(idea.id), "REFINE")
            opts = mock_client.generate_sync.call_args.kwargs["options"]
            assert opts["num_predict"] >= 4000

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_run_secondary_action_five_forces(self, mock_client_class, celery_app):
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": _json.dumps(
                    {
                        "competitive_rivalry": "Fragmented rivals compete on price in a growing market overall.",
                        "threat_of_substitutes": "Manual workarounds and spreadsheets persist widely.",
                        "threat_of_new_entrants": "Low capital needs but brand loyalty protects incumbents.",
                        "bargaining_power_of_buyers": "Many small buyers, price sensitive, low switching costs.",
                        "bargaining_power_of_suppliers": "Commodity inputs keep supplier power low.",
                        "market_attractiveness": "Attractive niche with differentiation openings.",
                        "primary_risks": ["Price war"],
                        "recommendations": ["Own a narrow vertical first"],
                    }
                ),
                "done": True,
            }
            idea = self._seed(db, email="admin_sec4@test.com")
            run_secondary_action(str(idea.id), "FIVE_FORCES")
            assert (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="FIVE_FORCES"
                ).count()
                == 1
            )

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_run_secondary_action_pestel(self, mock_client_class, celery_app):
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": _json.dumps(
                    {
                        "political": "Stable policy environment with supportive startup legislation.",
                        "economic": "Moderate inflation with steady consumer spending power.",
                        "social": "Growing sustainability culture among younger demographics.",
                        "technological": "Rapid AI tooling advances lower build costs.",
                        "environmental": "Tightening packaging rules raise compliance costs.",
                        "legal": "Standard consumer protection plus privacy duties.",
                        "opportunities": ["Green subsidies"],
                        "threats": ["Recession"],
                        "recommendations": ["Launch in subsidised regions"],
                    }
                ),
                "done": True,
            }
            idea = self._seed(db, email="admin_sec5@test.com")
            run_secondary_action(str(idea.id), "PESTEL")
            assert (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="PESTEL"
                ).count()
                == 1
            )

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_run_secondary_action_prd_doc(self, mock_client_class, celery_app):
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": _json.dumps(
                    {
                        "executive_summary": "Problem X for audience Y with KPI Z clearly stated here.",
                        "user_personas": "Primary persona works this way and feels that pain daily.",
                        "product_scope": "MVP must-haves listed, nice-to-haves deferred to phase two.",
                        "functional_requirements": "Given a user When they act Then the system responds.",
                        "non_functional_requirements": "99.9% uptime, encrypted data, GDPR compliant posture.",
                        "ux_guidelines": "Three-step flow with loading, empty and error states covered.",
                        "assumptions_risks": "Depends on API Q with fallback and mitigation plan.",
                        "open_questions": ["What is the pricing model?"],
                    }
                ),
                "done": True,
            }
            idea = self._seed(db, email="admin_sec6@test.com")
            run_secondary_action(str(idea.id), "PRD_DOC")
            assert (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="PRD_DOC"
                ).count()
                == 1
            )

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_run_secondary_action_prd_answers_in_prompt(
        self, mock_client_class, celery_app
    ):
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": _json.dumps(
                    {
                        "executive_summary": "Problem X for audience Y with KPI Z clearly stated here.",
                        "user_personas": "Primary persona works this way and feels that pain daily.",
                        "product_scope": "MVP must-haves listed, nice-to-haves deferred to phase two.",
                        "functional_requirements": "Given a user When they act Then the system responds.",
                        "non_functional_requirements": "99.9% uptime, encrypted data, GDPR compliant posture.",
                        "ux_guidelines": "Three-step flow with loading, empty and error states covered.",
                        "assumptions_risks": "Depends on API Q with fallback and mitigation plan.",
                        "open_questions": [],
                    }
                ),
                "done": True,
            }
            idea = self._seed(db, email="admin_sec7@test.com")
            run_secondary_action(
                str(idea.id), "PRD_DOC", extra_context={"answers": ["Freemium, $9/mo"]}
            )
            sent = mock_client.generate_sync.call_args.kwargs["prompt"]
            assert "USER ANSWERS" in sent
            assert "Freemium, $9/mo" in sent
            assert (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="PRD_DOC"
                ).count()
                == 1
            )

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_prd_rerun_accumulates_answers(self, mock_client_class, celery_app):
        """A PRD rerun keeps prior versions' answers on the new version.

        Regression: answers were stored per-version, so each rerun displayed
        only its own submission and earlier answers "disappeared".
        """
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": _json.dumps(
                    {
                        "executive_summary": "Problem X for audience Y with KPI Z clearly stated here.",
                        "user_personas": "Primary persona works this way and feels that pain daily.",
                        "product_scope": "MVP must-haves listed, nice-to-haves deferred to phase two.",
                        "functional_requirements": "Given a user When they act Then the system responds.",
                        "non_functional_requirements": "99.9% uptime, encrypted data, GDPR compliant posture.",
                        "ux_guidelines": "Three-step flow with loading, empty and error states covered.",
                        "assumptions_risks": "Depends on API Q with fallback and mitigation plan.",
                        "open_questions": ["What is the pricing model?"],
                    }
                ),
                "done": True,
            }
            idea = self._seed(db, email="admin_prd_accum@test.com")
            run_secondary_action(
                str(idea.id),
                "PRD_DOC",
                extra_context={
                    "answers": ["Q: What is the pricing model?\nA: Freemium"]
                },
            )
            run_secondary_action(
                str(idea.id),
                "PRD_DOC",
                extra_context={"answers": ["Q: Who is the buyer?\nA: Ops managers"]},
            )
            rows = (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="PRD_DOC"
                )
                .order_by(SecondaryActionResult.version)
                .all()
            )
            assert len(rows) == 2
            assert rows[1].is_current is True
            texts = " ".join(rows[1].answers or [])
            assert "Freemium" in texts
            assert "Ops managers" in texts

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_validation_error_strict_retry(self, mock_client_class, celery_app):
        """First bad schema output triggers one strict retry; success stored."""
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            good = _json.dumps(
                {
                    "elevator_pitch": "AI inventory management refined",
                    "target_audience": "Small retail businesses",
                    "core_value_proposition": "Automated stock optimization",
                    "monetization_strategy": "SaaS subscription",
                }
            )
            mock_client.generate_sync.side_effect = [
                {"response": _json.dumps({"wrong": "shape"}), "done": True},
                {"response": good, "done": True},
            ]
            idea = self._seed(db, email="admin_sec2@test.com")
            run_secondary_action(str(idea.id), "REFINE")
            assert mock_client.generate_sync.call_count == 2
            retry_prompt = mock_client.generate_sync.call_args_list[1].kwargs["prompt"]
            assert "FAILED validation" in retry_prompt
            assert (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="REFINE"
                ).count()
                == 1
            )

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_fenced_json_accepted(self, mock_client_class, celery_app):
        """Markdown fences around valid JSON no longer fail validation."""
        import json as _json

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            good = _json.dumps(
                {
                    "elevator_pitch": "AI inventory management refined",
                    "target_audience": "Small retail businesses",
                    "core_value_proposition": "Automated stock optimization",
                    "monetization_strategy": "SaaS subscription",
                }
            )
            mock_client.generate_sync.return_value = {
                "response": "```json\n" + good + "\n```",
                "done": True,
            }
            idea = self._seed(db, email="admin_sec3@test.com")
            run_secondary_action(str(idea.id), "REFINE")
            assert mock_client.generate_sync.call_count == 1
            assert (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea.id, action_type="REFINE"
                ).count()
                == 1
            )


class TestRunSecondaryActionTask:
    @patch("app.services.opencode_backend.opencode_preflight", return_value=None)
    @patch("app.tasks.ollama_tasks.OllamaClient")
    @patch("app.services.llm_backends.generate_for_prompt")
    def test_provider_override_routes_hosted_and_persists_context(
        self, mock_generate, mock_client_class, mock_preflight, celery_app
    ):
        """provider_override wins; model/skills/guidelines stored on the row."""
        import json as _json

        from app.services.llm_backends import GenerationResult

        with celery_app.app_context():
            from app.extensions import db
            from app.models import SecondaryActionResult
            from app.tasks.ollama_tasks import run_secondary_action

            mock_generate.return_value = GenerationResult(
                text=_json.dumps(
                    {
                        "elevator_pitch": "AI inventory management for small retailers",
                        "target_audience": "Small retail businesses",
                        "core_value_proposition": "Automated stock optimization",
                        "monetization_strategy": "SaaS subscription",
                    }
                ),
                model="opencode/big-pickle",
            )
            from app.extensions import db
            from app.models import Idea, PromptConfig, User, UserRole

            admin = User(email="admin_override@t.test", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()
            prompt = PromptConfig(
                title="Sec",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            idea = Idea(
                reference_code="IDEA-OV1",
                prompt_title="Test Prompt",
                raw_content="AI-powered inventory management for small retailers.",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            run_secondary_action(
                str(idea.id),
                "REFINE",
                model_override="opencode/big-pickle",
                extra_context={"skills": ["tdd"], "guidelines": []},
                provider_override="opencode",
            )
            shim = mock_generate.call_args.args[0]
            assert shim.provider == "opencode"
            assert shim.model_name == "opencode/big-pickle"
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type="REFINE"
            ).one()
            assert row.provider_used == "opencode"
            assert row.model_used == "opencode/big-pickle"
            assert row.skills_used == ["tdd"]

    @patch("app.services.opencode_backend.opencode_preflight", return_value=None)
    @patch("app.tasks.ollama_tasks.OllamaClient")
    @patch("app.services.llm_backends.generate_for_prompt")
    def test_provider_override_applies_without_prompt(
        self, mock_generate, mock_client_class, mock_preflight2, celery_app
    ):
        """Prompt-less ideas honor explicit overrides (regression).

        The old resolution discarded model_override and forced provider
        back to ollama whenever the idea had no prompt config.
        """
        import json as _json

        from app.services.llm_backends import GenerationResult

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, SecondaryActionResult, User, UserRole

            admin = User(email="admin_no_prompt@t.test", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()
            idea = Idea(
                reference_code="IDEA-NP1",
                prompt_title="T",
                raw_content="content",
                prompt_config_id=None,
            )
            db.session.add(idea)
            db.session.commit()

            from app.tasks.ollama_tasks import run_secondary_action

            mock_generate.return_value = GenerationResult(
                text=_json.dumps(
                    {
                        "elevator_pitch": "AI inventory management for small retailers",
                        "target_audience": "Small retail businesses",
                        "core_value_proposition": "Automated stock optimization",
                        "monetization_strategy": "SaaS subscription",
                    }
                ),
                model="opencode/big-pickle",
            )
            run_secondary_action(
                str(idea.id),
                "REFINE",
                model_override="opencode/big-pickle",
                provider_override="opencode",
            )
            shim = mock_generate.call_args.args[0]
            assert shim.provider == "opencode"
            assert shim.model_name == "opencode/big-pickle"
            row = SecondaryActionResult.query.filter_by(
                idea_id=idea.id, action_type="REFINE"
            ).one()
            assert row.provider_used == "opencode"

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_run_secondary_action_refine(self, mock_client_class, celery_app):
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        mock_client.generate_sync.return_value = {
            "response": json.dumps(
                {
                    "elevator_pitch": "AI inventory management for small retailers",
                    "target_audience": "Small retail businesses",
                    "core_value_proposition": "Automated stock optimization",
                    "monetization_strategy": "SaaS subscription",
                }
            ),
            "done": True,
        }

        with celery_app.app_context():
            from app.extensions import db
            from app.models import (
                Idea,
                PromptConfig,
                SecondaryActionResult,
                User,
                UserRole,
            )
            from app.tasks.ollama_tasks import run_secondary_action

            # Create admin user
            admin = User(email="admin_refine@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            # Create prompt
            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            # Create idea
            idea = Idea(
                reference_code="IDEA-8101",
                prompt_title="Test Prompt",
                raw_content="AI-powered inventory management for small retailers using computer vision.",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": json.dumps(
                    {
                        "elevator_pitch": "AI inventory management for small retailers",
                        "target_audience": "Small retail businesses",
                        "core_value_proposition": "Automated stock optimization",
                        "monetization_strategy": "SaaS subscription",
                    }
                ),
                "done": True,
            }

            run_secondary_action(str(idea_id), "REFINE")

            result = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="REFINE"
            ).first()

            assert result is not None
            assert result.action_type == "REFINE"
            assert result.model_used == "llama3:8b"
            assert "elevator_pitch" in result.result_data

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_prd_rerun_creates_new_version(self, mock_client_class, celery_app):
        """PRD recreate appends v2 and supersedes v1 (threads stay pinned)."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        prd_payload = {
            "executive_summary": "Problem X for audience Y with KPI Z clearly stated here.",
            "user_personas": "Primary persona works this way and feels that pain daily.",
            "product_scope": "MVP must-haves listed, nice-to-haves deferred to phase two.",
            "functional_requirements": "Given a user When they act Then the system responds accordingly.",
            "non_functional_requirements": "99.9% uptime, encrypted data, GDPR compliant posture.",
            "ux_guidelines": "Three-step flow with loading, empty and error states covered.",
            "assumptions_risks": "Depends on API Q with fallback and mitigation plan.",
            "open_questions": [],
        }
        mock_client.generate_sync.return_value = {
            "response": json.dumps(prd_payload),
            "done": True,
        }

        with celery_app.app_context():
            from app.extensions import db
            from app.models import (
                Idea,
                PromptConfig,
                SecondaryActionResult,
                User,
                UserRole,
            )
            from app.tasks.ollama_tasks import run_secondary_action

            admin = User(email="admin_prdver@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            idea = Idea(
                reference_code="IDEA-8201",
                prompt_title="Test Prompt",
                raw_content="AI-powered inventory management for small retailers.",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

            run_secondary_action(str(idea_id), "PRD_DOC")
            run_secondary_action(str(idea_id), "PRD_DOC")

            rows = (
                SecondaryActionResult.query.filter_by(
                    idea_id=idea_id, action_type="PRD_DOC"
                )
                .order_by(SecondaryActionResult.version)
                .all()
            )
            assert [r.version for r in rows] == [1, 2]
            assert [r.is_current for r in rows] == [False, True]

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_prd_answers_persisted_on_version(self, mock_client_class, celery_app):
        """Human answers to open questions are stored on the regenerated
        version (UI regression: answers vanished after regenerate)."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        prd_payload = {
            "executive_summary": "Problem X for audience Y with KPI Z clearly stated here.",
            "user_personas": "Primary persona works this way and feels that pain daily.",
            "product_scope": "MVP must-haves listed, nice-to-haves deferred to phase two.",
            "functional_requirements": "Given a user When they act Then the system responds accordingly.",
            "non_functional_requirements": "99.9% uptime, encrypted data, GDPR compliant posture.",
            "ux_guidelines": "Three-step flow with loading, empty and error states covered.",
            "assumptions_risks": "Depends on API Q with fallback and mitigation plan.",
            "open_questions": [],
        }
        mock_client.generate_sync.return_value = {
            "response": json.dumps(prd_payload),
            "done": True,
        }

        with celery_app.app_context():
            from app.extensions import db
            from app.models import (
                Idea,
                PromptConfig,
                SecondaryActionResult,
                User,
                UserRole,
            )
            from app.tasks.ollama_tasks import run_secondary_action

            admin = User(email="admin_prdans@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            idea = Idea(
                reference_code="IDEA-8202",
                prompt_title="Test Prompt",
                raw_content="AI-powered inventory management for small retailers.",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

            answers = ["Q: What is the pricing model?\nA: Freemium, $9/mo"]
            run_secondary_action(
                str(idea_id), "PRD_DOC", extra_context={"answers": answers}
            )

            result = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="PRD_DOC"
            ).first()
            assert result.answers == answers
            assert result.to_dict()["answers"] == answers

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_run_secondary_action_competitors(self, mock_client_class, celery_app):
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        mock_client.generate_sync.return_value = {
            "response": json.dumps(
                {
                    "direct_competitors": [
                        {
                            "name": "Sortly",
                            "description": "Inventory app",
                            "advantage_over_idea": "Established user base",
                        }
                    ],
                    "indirect_competitors": ["Excel spreadsheets"],
                    "differentiator": "AI-powered computer vision",
                    "barriers_to_entry": ["Data acquisition", "Model accuracy"],
                }
            ),
            "done": True,
        }

        with celery_app.app_context():
            from app.extensions import db
            from app.models import (
                Idea,
                PromptConfig,
                SecondaryActionResult,
                User,
                UserRole,
            )
            from app.tasks.ollama_tasks import run_secondary_action

            # Create admin user
            admin = User(email="admin_comp@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            # Create prompt
            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            # Create idea
            idea = Idea(
                reference_code="IDEA-8102",
                prompt_title="Test Prompt",
                raw_content="AI-powered inventory management for small retailers using computer vision.",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": json.dumps(
                    {
                        "direct_competitors": [
                            {
                                "name": "Sortly",
                                "description": "Inventory app",
                                "advantage_over_idea": "Established user base",
                            }
                        ],
                        "indirect_competitors": ["Excel spreadsheets"],
                        "differentiator": "AI-powered computer vision",
                        "barriers_to_entry": ["Data acquisition", "Model accuracy"],
                    }
                ),
                "done": True,
            }

            run_secondary_action(str(idea_id), "COMPETITORS")

            result = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="COMPETITORS"
            ).first()

            assert result is not None
            assert result.action_type == "COMPETITORS"
            assert "direct_competitors" in result.result_data

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_run_secondary_action_model_override(self, mock_client_class, celery_app):
        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea, PromptConfig, User, UserRole
            from app.tasks.ollama_tasks import run_secondary_action

            # Create admin user
            admin = User(email="admin_override@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            # Create prompt
            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            # Create idea
            idea = Idea(
                reference_code="IDEA-8103",
                prompt_title="Test Prompt",
                raw_content="AI-powered inventory management for small retailers using computer vision.",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()
            idea_id = idea.id

            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.generate_sync.return_value = {
                "response": json.dumps(
                    {
                        "elevator_pitch": "AI inventory management",
                        "target_audience": "Small retailers",
                        "core_value_proposition": "Automated stock optimization",
                        "monetization_strategy": "SaaS subscription",
                    }
                ),
                "done": True,
            }

            run_secondary_action(str(idea_id), "REFINE", model_override="mistral:7b")

            # Verify model_override was used
            call_args = mock_client_class.return_value.generate_sync.call_args
            assert call_args.kwargs["model"] == "mistral:7b"

    def test_drop_answered_questions(self, celery_app):
        """Regenerated open questions must not repeat already-answered ones
        (UI regression: same questions came back plus new ones)."""
        with celery_app.app_context():
            from app.extensions import db
            from app.models import (
                Idea,
                PromptConfig,
                SecondaryActionResult,
                User,
                UserRole,
            )
            from app.schemas.ollama_schemas import PrdOutput
            from app.tasks.ollama_tasks import _drop_answered_questions

            admin = User(email="admin_dedupq@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            prompt = PromptConfig(
                title="Test",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()

            idea = Idea(
                reference_code="IDEA-8301",
                prompt_title="Test Prompt",
                raw_content="Some content here.",
                prompt_config_id=prompt.id,
            )
            db.session.add(idea)
            db.session.commit()

            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type="PRD_DOC",
                    model_used="m",
                    result_data={},
                    answers=["Q: What is the pricing model?\nA: Freemium, $9/mo"],
                )
            )
            db.session.commit()

            base = {
                "executive_summary": "Problem X for audience Y with KPI Z clearly stated here.",
                "user_personas": "Primary persona works this way and feels that pain daily.",
                "product_scope": "MVP must-haves listed, nice-to-haves deferred to phase two.",
                "functional_requirements": "Given a user When they act Then the system responds accordingly.",
                "non_functional_requirements": "99.9% uptime, encrypted data, GDPR compliant posture.",
                "ux_guidelines": "Three-step flow with loading, empty and error states covered.",
                "assumptions_risks": "Depends on API Q with fallback and mitigation plan.",
            }
            validated = PrdOutput(
                **base,
                open_questions=[
                    "What is the pricing model?",
                    "Which platform should launch first?",
                ],
            )
            out = _drop_answered_questions(validated, idea.id, "PRD_DOC")
            assert out.open_questions == ["Which platform should launch first?"]

            # No prior answers: untouched.
            validated2 = PrdOutput(**base, open_questions=["Anything unclear?"])
            out2 = _drop_answered_questions(validated2, idea.id, "REFINE")
            assert out2.open_questions == ["Anything unclear?"]


class TestCheckDuePromptsTask:
    @patch("app.tasks.ollama_tasks.generate_idea")
    def test_check_due_prompts(self, mock_generate_idea, celery_app):
        with celery_app.app_context():
            from datetime import datetime, timedelta, timezone

            from app.extensions import db
            from app.models import PromptConfig, User, UserRole
            from app.tasks.ollama_tasks import check_due_prompts

            admin = User(email="admin_due@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()

            # Due prompt
            due_prompt = PromptConfig(
                title="Due Prompt",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                created_by_id=admin.id,
                next_run_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            )

            # Not due prompt
            future_prompt = PromptConfig(
                title="Future Prompt",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=True,
                created_by_id=admin.id,
                next_run_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )

            # Inactive prompt
            inactive_prompt = PromptConfig(
                title="Inactive Prompt",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                is_active=False,
                created_by_id=admin.id,
                next_run_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            )

            db.session.add_all([due_prompt, future_prompt, inactive_prompt])
            db.session.commit()

            # The mocked .delay() returns a MagicMock; give its .id a real
            # string so run.job_id binds on commit.
            mock_generate_idea.delay.return_value.id = "mock-job-id"

            check_due_prompts()

            # Should only enqueue the due active prompt
            mock_generate_idea.delay.assert_called_once()


class TestRecordFailure_format:
    def test_empty_message_exception_keeps_class_name(self, celery_app):
        """httpx ConnectTimeout str() is empty — must not become 'Unknown error'."""
        with celery_app.app_context():
            from app.extensions import db
            from app.models import PromptConfig, PromptRun, User, UserRole
            from app.tasks.ollama_tasks import _record_failure

            admin = User(email="admin_fmterr@test.com", role=UserRole.ADMIN)
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.commit()
            prompt = PromptConfig(
                title="Fmt",
                prompt_body="Test",
                interval_minutes=60,
                model_name="llama3:8b",
                created_by_id=admin.id,
            )
            db.session.add(prompt)
            db.session.commit()
            run = PromptRun(prompt_config_id=prompt.id, triggered_by="manual")
            db.session.add(run)
            db.session.commit()
            run_id = run.id

            import httpx

            _record_failure(str(run_id), httpx.ConnectTimeout(""))

            db.session.expire_all()
            run = PromptRun.query.get(run_id)
            assert run.status.value == "FAILED"
            assert run.error == "ConnectTimeout"


class TestSlackHook:
    def _valid_response(self):
        return {
            "response": json.dumps(
                {
                    "elevator_pitch": "AI-powered inventory management for small retailers",
                    "target_audience": "Small retail businesses",
                    "core_value_proposition": "Automated stock optimization",
                    "monetization_strategy": "SaaS subscription",
                }
            ),
            "done": True,
        }

    def _seed_prompt(self, db, channel, email):
        from app.models import PromptConfig, User, UserRole

        admin = User(email=email, role=UserRole.ADMIN)
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()
        prompt = PromptConfig(
            title="Slack Hook Prompt",
            prompt_body="Generate a business idea",
            interval_minutes=1440,
            model_name="llama3:8b",
            temperature=0.7,
            is_active=True,
            slack_channel=channel,
            created_by_id=admin.id,
        )
        db.session.add(prompt)
        db.session.commit()
        return prompt.id

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_posts_to_configured_channel(self, mock_client_class, celery_app):
        from unittest.mock import patch as _patch

        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.generate_sync.return_value = self._valid_response()

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea
            from app.tasks.ollama_tasks import generate_idea

            prompt_id = self._seed_prompt(db, "#ideas", "admin_hook@test.com")
            with _patch("app.services.slack_service.post_idea") as mock_post:
                generate_idea(str(prompt_id))
                assert mock_post.call_count == 1
                assert mock_post.call_args.args[0] == "#ideas"

            assert Idea.query.filter_by(prompt_config_id=prompt_id).count() == 1

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_no_channel_no_post(self, mock_client_class, celery_app):
        from unittest.mock import patch as _patch

        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.generate_sync.return_value = self._valid_response()

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea
            from app.tasks.ollama_tasks import generate_idea

            prompt_id = self._seed_prompt(db, None, "admin_hook2@test.com")
            with _patch("app.services.slack_service.post_idea") as mock_post:
                generate_idea(str(prompt_id))
                assert mock_post.call_count == 0

            assert Idea.query.filter_by(prompt_config_id=prompt_id).count() == 1

    @patch("app.tasks.ollama_tasks.OllamaClient")
    def test_post_failure_does_not_break_generation(
        self, mock_client_class, celery_app
    ):
        from unittest.mock import patch as _patch

        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.generate_sync.return_value = self._valid_response()

        with celery_app.app_context():
            from app.extensions import db
            from app.models import Idea
            from app.tasks.ollama_tasks import generate_idea

            prompt_id = self._seed_prompt(db, "#ideas", "admin_hook3@test.com")
            with _patch(
                "app.services.slack_service.post_idea",
                side_effect=RuntimeError("slack down"),
            ):
                generate_idea(str(prompt_id))  # must not raise

            assert Idea.query.filter_by(prompt_config_id=prompt_id).count() == 1


def test_secondary_falls_back_to_role_fallback_model(celery_app):
    """REQ.134: role fallback_model runs when the primary model is not
    installed, and the run records the model that actually ran."""
    import json as _json
    from unittest.mock import MagicMock, patch

    with celery_app.app_context():
        from app.extensions import db
        from app.models import (
            Idea,
            Instance,
            ModelRoleConfig,
            PromptConfig,
            PromptRun,
            User,
            UserRole,
        )
        from app.tasks.ollama_tasks import run_secondary_action

        inst = Instance(number=144, name="Fallback", is_free=False)
        db.session.add(inst)
        db.session.flush()
        admin = User(email="fallback@t.test", role=UserRole.ADMIN)
        admin.set_password("password123")
        db.session.add(admin)
        db.session.flush()
        prompt = PromptConfig(
            title="P",
            prompt_body="b",
            interval_minutes=60,
            model_name="prompt-model",
            temperature=0.2,
            created_by_id=admin.id,
            instance_id=inst.id,
        )
        db.session.add(prompt)
        db.session.flush()
        idea = Idea(
            reference_code="IDEA-FB1",
            prompt_title="t",
            raw_content="c",
            prompt_config_id=prompt.id,
            instance_id=inst.id,
            status="SHIP",
        )
        db.session.add(idea)
        db.session.flush()
        db.session.add(
            ModelRoleConfig(
                instance_id=inst.id,
                role="analysis",
                provider="ollama",
                model_name="missing-primary:14b",
                fallback_model="fallback-model:7b",
            )
        )
        run = PromptRun(
            prompt_config_id=prompt.id,
            action_type="REFINE",
            idea_id=idea.id,
            triggered_by="manual",
            provider="ollama",
            model="missing-primary:14b",
            queue="ollama",
        )
        db.session.add(run)
        db.session.commit()
        idea_id, run_id = str(idea.id), str(run.id)

    with patch("app.tasks.ollama_tasks.OllamaClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.is_model_available.side_effect = (
            lambda name: name == "fallback-model:7b"
        )
        mock_client.generate_sync.return_value = {
            "response": _json.dumps(
                {
                    "elevator_pitch": "AI inventory management refined",
                    "target_audience": "Small retail businesses",
                    "core_value_proposition": "Automated stock optimization",
                    "monetization_strategy": "SaaS subscription",
                }
            ),
            "done": True,
        }
        with celery_app.app_context():
            run_secondary_action(idea_id, "REFINE", run_id=run_id)
            assert mock_client.generate_sync.call_args.kwargs["model"] == (
                "fallback-model:7b"
            )
            db.session.expire_all()
            refreshed = db.session.get(PromptRun, run_id)
            assert refreshed.model == "fallback-model:7b"
            assert refreshed.status.value == "SUCCESS"


def test_pipeline_child_failure_is_recorded_immediately(celery_app):
    """BUG.163: direct pipeline children must not wait 45 min as orphans.

    A full-pipeline child is called as a plain function, so Celery retry
    counters stay at zero. Its failure must still be written to the child
    PromptRun with the real validation error, not left RUNNING for the
    orphan reconciler to mislabel as a lost worker job.
    """
    import json as _json
    from unittest.mock import MagicMock, patch

    from pydantic import ValidationError

    with celery_app.app_context():
        from app.extensions import db
        from app.models import (
            Idea,
            Instance,
            ModelRoleConfig,
            PromptConfig,
            PromptRun,
            PromptRunStatus,
            User,
            UserRole,
        )
        from app.tasks.ollama_tasks import run_secondary_action

        inst = Instance(number=147, name="PipeChild", is_free=False)
        db.session.add(inst)
        db.session.flush()
        admin = User(email="pipechild@t.test", role=UserRole.ADMIN)
        admin.set_password("password123")
        db.session.add(admin)
        db.session.flush()
        prompt = PromptConfig(
            title="P",
            prompt_body="make ideas",
            interval_minutes=60,
            model_name="prompt-model",
            provider="ollama",
            created_by_id=admin.id,
            instance_id=inst.id,
        )
        db.session.add(prompt)
        db.session.flush()
        idea = Idea(
            reference_code="IDEA-PC1",
            prompt_title="T",
            raw_content="A short pitch.",
            status="SPARK",
            prompt_config_id=prompt.id,
            instance_id=inst.id,
        )
        db.session.add(idea)
        db.session.flush()
        db.session.add(
            ModelRoleConfig(
                instance_id=inst.id,
                role="analysis",
                provider="ollama",
                model_name="test-analysis:1",
            )
        )
        child = PromptRun(
            instance_id=inst.id,
            idea_id=idea.id,
            action_type="PRD_DOC",
            triggered_by="full_pipeline",
            status=PromptRunStatus.PENDING,
            job_type="ai",
        )
        db.session.add(child)
        db.session.commit()
        idea_id, child_id = str(idea.id), str(child.id)

    with patch("app.tasks.ollama_tasks.OllamaClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.is_model_available.return_value = True
        # Both the first call and the strict schema retry return `{}`.
        mock_client.generate_sync.return_value = {
            "response": _json.dumps({}),
            "done": True,
        }
        with celery_app.app_context():
            import pytest

            with pytest.raises(ValidationError):
                run_secondary_action(idea_id, "PRD_DOC", run_id=child_id)
            db.session.expire_all()
            updated = db.session.get(PromptRun, child_id)
            assert updated.status == PromptRunStatus.FAILED
            assert "validation" in (updated.error or "").lower()
            assert updated.provider == "ollama"
            assert updated.model == "test-analysis:1"
            assert updated.queue == "ollama"
