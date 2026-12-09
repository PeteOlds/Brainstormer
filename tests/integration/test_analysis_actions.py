"""The three critical-analysis actions are registered and runnable."""

import json
from unittest.mock import patch

from app.extensions import db
from app.models import Idea, IdeaStatus, SecondaryActionResult
from app.schemas.ollama_schemas import (
    InversionOutput,
    MomTestOutput,
    PreMortemOutput,
    RegulatoryOutput,
    RiskRegisterOutput,
    SwotOutput,
    UnitEconomicsOutput,
    ValuePropositionCanvasOutput,
    get_action_schema,
)
from app.services.prompt_templates import get_prompt_template
from app.services.secondary_actions import get_action, list_actions
from tests.integration.test_build import make_instance, seed_idea

KEYS = (
    "PRE_MORTEM",
    "INVERSION",
    "MOM_TEST",
    "VALUE_PROPOSITION_CANVAS",
    "SWOT",
    "UNIT_ECONOMICS",
    "REGULATORY",
    "RISK_REGISTER",
)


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
    assert ValuePropositionCanvasOutput.model_validate_json(
        '{"customer_profile":"Solo founders building for niche audiences",'
        '"jobs_pains_gains":"Creators who lack a distribution channel",'
        '"value_map":"Products that reduce friction create gains",'
        '"strongest_fit":"Strongest fit between audience and proposition",'
        '"mismatches":[]}'
    )
    assert SwotOutput.model_validate_json('{"strategic_insights":["Win the niche"]}')
    assert UnitEconomicsOutput.model_validate_json(
        '{"cac":"Customer acquisition cost is ten thousand dollars",'
        '"arpu_aov":"Average revenue per user is twenty five dollars",'
        '"gross_margin":"Gross margin is sixty percent",'
        '"ltv":"Lifetime value is five hundred dollars",'
        '"ltv_cac_ratio":"LTV to CAC ratio is three point three",'
        '"cac_payback":"CAC payback period is eight months",'
        '"burn_break_even":"Burn multiple is two point five",'
        '"sensitivity":"Sensitivity varies by cohort"}'
    )
    assert RegulatoryOutput.model_validate_json("{}")
    assert RiskRegisterOutput.model_validate_json(
        '{"risks":[{"likelihood":"high","impact":"high"}]}'
    )


def test_value_proposition_canvas_action_runs_and_stores_result(celery_app):
    from app.tasks.ollama_tasks import run_secondary_action

    with celery_app.app_context():
        inst = make_instance(199, "ValuePropCanvas")
        idea = seed_idea(db, inst.id, email="vpc@t.test", status="SPARK")
        idea_id = str(idea.id)

    payload = {
        "customer_profile": "Solo founders building for niche audiences",
        "jobs_pains_gains": "Creators who lack a distribution channel today",
        "value_map": "Products that reduce friction create gains",
        "strongest_fit": "Strongest fit between audience and proposition",
        "mismatches": ["Unclear pricing"],
    }
    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(payload)
            }
            run_secondary_action(idea_id, "VALUE_PROPOSITION_CANVAS", run_id=None)
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="VALUE_PROPOSITION_CANVAS"
        ).first()
        assert row is not None
        assert row.result_data["strongest_fit"] == (
            "Strongest fit between audience and proposition"
        )


def test_swot_action_runs_and_stores_result(celery_app):
    from app.tasks.ollama_tasks import run_secondary_action

    with celery_app.app_context():
        inst = make_instance(199, "SWOT")
        idea = seed_idea(db, inst.id, email="swot@t.test", status="SPARK")
        idea_id = str(idea.id)

    payload = {
        "strengths": ["Strong team"],
        "weaknesses": ["No channel"],
        "opportunities": ["New market"],
        "threats": ["Big competitor"],
        "strategic_insights": ["Focus on niche"],
    }
    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(payload)
            }
            run_secondary_action(idea_id, "SWOT", run_id=None)
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="SWOT"
        ).first()
        assert row is not None
        assert row.result_data["strategic_insights"] == ["Focus on niche"]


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


def test_unit_economics_action_runs_and_stores_result(celery_app):
    from app.tasks.ollama_tasks import run_secondary_action

    with celery_app.app_context():
        inst = make_instance(199, "UnitEcon")
        idea = seed_idea(db, inst.id, email="ue@t.test", status="SPARK")
        idea_id = str(idea.id)

    payload = {
        "cac": "Customer acquisition cost is ten thousand dollars",
        "arpu_aov": "Average revenue per user is twenty five dollars",
        "gross_margin": "Gross margin is sixty percent",
        "ltv": "Lifetime value is five hundred dollars",
        "ltv_cac_ratio": "LTV to CAC ratio is three point three",
        "cac_payback": "CAC payback period is eight months",
        "burn_break_even": "Burn multiple is two point five",
        "sensitivity": "Sensitivity varies by cohort",
    }
    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(payload)
            }
            run_secondary_action(idea_id, "UNIT_ECONOMICS", run_id=None)
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="UNIT_ECONOMICS"
        ).first()
        assert row is not None
        assert row.result_data["ltv"] == "Lifetime value is five hundred dollars"


def test_regulatory_action_runs_and_stores_result(celery_app):
    from app.tasks.ollama_tasks import run_secondary_action

    with celery_app.app_context():
        inst = make_instance(199, "Reg")
        idea = seed_idea(db, inst.id, email="reg@t.test", status="SPARK")
        idea_id = str(idea.id)

    payload = {
        "compliance_areas": ["Data privacy", "Health claims"],
        "ip_notes": ["Patent landscape unclear"],
        "counsel_questions": ["Is the use case patentable"],
    }
    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(payload)
            }
            run_secondary_action(idea_id, "REGULATORY", run_id=None)
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="REGULATORY"
        ).first()
        assert row is not None
        assert row.result_data["compliance_areas"] == ["Data privacy", "Health claims"]


def test_risk_register_action_runs_and_stores_result(celery_app):
    from app.tasks.ollama_tasks import run_secondary_action

    with celery_app.app_context():
        inst = make_instance(199, "RiskReg")
        idea = seed_idea(db, inst.id, email="risk@t.test", status="SPARK")
        idea_id = str(idea.id)

    payload = {
        "risks": [
            {
                "likelihood": "Medium",
                "impact": "High",
                "early_warning": "Churn signals appear",
                "mitigation": "Pilot cohort",
                "contingency": "Fallback positioning",
                "owner": "Founder",
            }
        ]
    }
    with celery_app.app_context():
        with patch("app.tasks.ollama_tasks.OllamaClient") as mock_cls:
            mock_cls.return_value.generate_sync.return_value = {
                "response": json.dumps(payload)
            }
            run_secondary_action(idea_id, "RISK_REGISTER", run_id=None)
        row = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="RISK_REGISTER"
        ).first()
        assert row is not None
        assert row.result_data["risks"][0]["likelihood"] == "Medium"
