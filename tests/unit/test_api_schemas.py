"""Boundary contracts for idea creation and action runs."""

import pytest
from pydantic import ValidationError

from app.schemas.api_schemas import ActionRequest, IdeaCreateRequest


def test_idea_request_accepts_minimal_payload_and_ignores_extras():
    payload = IdeaCreateRequest.model_validate(
        {"prompt_title": "Idea", "raw_content": "Body", "future_field": 1}
    )
    assert payload.prompt_title == "Idea"
    assert not hasattr(payload, "future_field")


def test_idea_request_rejects_empty_title_and_bad_child_kind():
    with pytest.raises(ValidationError):
        IdeaCreateRequest.model_validate({"prompt_title": "", "raw_content": "Body"})
    with pytest.raises(ValidationError):
        IdeaCreateRequest.model_validate(
            {
                "prompt_title": "Idea",
                "raw_content": "Body",
                "child_kind": "random",
            }
        )


def test_action_request_defaults_and_bounds():
    assert ActionRequest.model_validate({"action_type": "REFINE"}).build_stage == 1
    with pytest.raises(ValidationError):
        ActionRequest.model_validate({"action_type": "BUILD_CODE", "build_stage": 9})


def test_action_request_keeps_existing_extra_fields_optional():
    payload = ActionRequest.model_validate(
        {
            "action_type": "BUILD_CODE",
            "target_id": "abc",
            "confirm": True,
            "skills": ["a"],
            "answers": ["yes"],
        }
    )
    assert payload.confirm is True
    assert payload.skills == ["a"]
    assert payload.answers == ["yes"]


def test_prd_output_accepts_structured_sections():
    """BUG.108: the restructured Brief schema (bullets + FR items)."""
    from app.schemas.ollama_schemas import PrdOutput

    out = PrdOutput.model_validate(
        {
            "executive_summary": "A clear problem worth solving for busy teams.",
            "user_personas": ["Busy founder: needs weekly reports in minutes"],
            "product_scope": {
                "must_have": ["Dashboard"],
                "nice_to_have": ["Exports"],
            },
            "functional_requirements": [
                {
                    "id": "FR-01",
                    "title": "Weekly report",
                    "description": "Users generate a weekly report.",
                    "acceptance_criteria": [
                        "Given data When scheduled Then a report is sent"
                    ],
                }
            ],
            "non_functional_requirements": ["Responds in under 2 seconds"],
            "ux_guidelines": ["One-thumb navigation"],
            "assumptions_risks": ["Email delivery available"],
            "open_questions": ["Which day for the report?"],
        }
    )
    assert out.product_scope.must_have == ["Dashboard"]
    assert out.functional_requirements[0].id == "FR-01"


def test_prd_output_coerces_legacy_string_sections():
    """BUG.108: pre-restructure prose replies still validate."""
    from app.schemas.ollama_schemas import PrdOutput

    out = PrdOutput.model_validate(
        {
            "executive_summary": "A clear problem worth solving for busy teams.",
            "user_personas": "- Founder: busy shop owner\n- Staff: needs roster",
            "product_scope": "MVP does everything in one screen.",
            "functional_requirements": "Users can log in with email.",
            "non_functional_requirements": "Must respond in under 2 seconds.",
            "ux_guidelines": "Simple navigation.",
            "assumptions_risks": "2FA is required for admins.",
            "open_questions": [],
        }
    )
    assert out.user_personas == [
        "Founder: busy shop owner",
        "Staff: needs roster",
    ]
    assert out.product_scope.must_have == ["MVP does everything in one screen."]
    assert out.functional_requirements[0].description == (
        "Users can log in with email."
    )
    # Digit-leading text survives bullet stripping.
    assert out.assumptions_risks == ["2FA is required for admins."]


def test_prd_output_flattens_object_personas_and_aliases():
    """BUG.108 live-probe regression: llama3 returned personas as objects
    (`{Persona: …, pain_points: […]}`) and FR items under alias keys."""
    from app.schemas.ollama_schemas import PrdOutput

    out = PrdOutput.model_validate(
        {
            "executive_summary": "A clear problem worth solving for busy teams.",
            "user_personas": [
                {
                    "Persona": "Ops Manager",
                    "pain_points": ["slow reports", "manual spreadsheets"],
                }
            ],
            "product_scope": {"must-have": ["Dashboard"], "future": ["Exports"]},
            "functional_requirements": [
                {
                    "number": "FR-01",
                    "name": "Weekly report",
                    "text": "Users generate a weekly report.",
                    "criteria": ["Given data When scheduled Then report sent"],
                }
            ],
            "non_functional_requirements": [{"text": "Fast"}],
            "ux_guidelines": ["Simple"],
            "assumptions_risks": ["None"],
            "open_questions": [],
        }
    )
    assert "Ops Manager" in out.user_personas[0]
    assert "slow reports" in out.user_personas[0]
    assert out.product_scope.must_have == ["Dashboard"]
    assert out.product_scope.nice_to_have == ["Exports"]
    req = out.functional_requirements[0]
    assert (req.id, req.title) == ("FR-01", "Weekly report")
    assert req.description == "Users generate a weekly report."
    assert out.non_functional_requirements == ["Fast"]


def test_secondary_outputs_coerce_local_model_shapes():
    """BUG.109 regression: shapes llama3 actually returned on IDEA-11233
    (string-for-list, dict items, omitted required lists, dict prose)."""
    from app.schemas.ollama_schemas import (
        GtmStrategyOutput,
        HypothesisTestOutput,
        RegulatoryOutput,
        RiskRegisterOutput,
        ValuePropositionCanvasOutput,
    )

    reg = RegulatoryOutput.model_validate(
        {
            "compliance_areas": "GDPR applies to EU users",
            "ip_notes": "Patent landscape unchecked",
            "counsel_questions": ["Who owns the IP?"],
        }
    )
    assert reg.ip_notes == ["Patent landscape unchecked"]

    hyp = HypothesisTestOutput.model_validate(
        {
            "assumptions_matrix": "Demand assumed from interviews conducted.",
            "experiments": [{"hypothesis_id": "H1", "action": "Landing page test"}],
            # hypotheses/roadmap_phases omitted entirely
        }
    )
    assert hyp.hypotheses == [] and hyp.roadmap_phases == []
    assert "Landing page test" in hyp.experiments[0]

    gtm = GtmStrategyOutput.model_validate(
        {
            "market_segmentation": {"segment": "SMB retailers across New Zealand"},
            "value_proposition": "Stockouts prevented automatically.",
            "pricing_packaging": "Per-store subscription pricing tiers.",
            "acquisition_channels": "Word of mouth and partner referrals.",
            "marketing_launch_plan": "Launch in one city first then expand.",
            "success_metrics": "Weekly active stores and churn measured.",
            # launch_roadmap omitted
        }
    )
    assert "SMB retailers" in gtm.market_segmentation
    assert gtm.launch_roadmap == []

    vpc = ValuePropositionCanvasOutput.model_validate(
        {
            "customer_profile": {"jobs": "Keep shelves stocked daily"},
            "jobs_pains_gains": "Stockouts cost sales every day today.",
            "value_map": {"products": "Inventory autopilot alerts"},
            "strongest_fit": "Alerts match the top pain of stockouts.",
            "mismatches": "No mobile app in MVP scope yet",
        }
    )
    assert "Keep shelves stocked" in vpc.customer_profile
    assert vpc.mismatches == ["No mobile app in MVP scope yet"]

    risk = RiskRegisterOutput.model_validate(
        {"risks": ["Vendor lock-in on the model provider", {"likelihood": "Low"}]}
    )
    assert risk.risks[0].mitigation == "Vendor lock-in on the model provider"
    assert risk.risks[1].likelihood == "Low"
