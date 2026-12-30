"""Registry metadata used by the idea detail tab strip.

The UI gives ``action`` entries their own lifecycle tab (Brief, Design, Build)
and folds everything else into the single Analysis tab, so the split has to
live on the registry rather than in a hardcoded UI list.
"""

from app.services.secondary_actions import ANALYSIS_GROUPS, get_action, list_actions


def test_every_action_has_a_category():
    actions = list_actions()
    assert actions, "registry must not be empty"
    assert {a["category"] for a in actions} == {"action", "analysis"}


def test_action_category_matches_lifecycle_steps():
    action_keys = {a["key"] for a in list_actions() if a["category"] == "action"}
    assert action_keys == {"PRD_DOC", "DESIGN_DOC", "BUILD_CODE"}


def test_analysis_category_holds_exploratory_actions():
    analysis_keys = {a["key"] for a in list_actions() if a["category"] == "analysis"}
    assert {"COMPETITORS", "FIVE_FORCES", "PESTEL", "BUSINESS_MODEL_CANVAS"} <= (
        analysis_keys
    )
    assert "VALUE_PROPOSITION_CANVAS" in analysis_keys
    assert "SWOT" in analysis_keys
    assert "REGULATORY" in analysis_keys
    assert "RISK_REGISTER" in analysis_keys


def test_analysis_actions_carry_grouping():
    """REQ.103-107 + BUG.102: selection buttons and the Analysis list
    group by these registry labels, in this order, on both surfaces."""
    groups = {
        a["key"]: a.get("group") for a in list_actions() if a["category"] == "analysis"
    }
    refinement = "Idea Refinement & Definition"
    capability = "Internal Capability & Business Model Viability"
    market = "Market & Competition"
    risk = "Negative & Risk"
    assert groups["USER_STORIES"] == refinement
    assert groups["VALUE_PROPOSITION_CANVAS"] == refinement
    assert groups["MOM_TEST"] == refinement
    assert groups["VRIO"] == capability
    assert groups["BUSINESS_MODEL_CANVAS"] == capability
    assert groups["UNIT_ECONOMICS"] == capability
    assert groups["SWOT"] == capability
    assert groups["FEASIBILITY_SCORE"] == capability
    assert groups["HYPOTHESIS_TEST"] == capability
    assert groups["COMPETITORS"] == market
    assert groups["FIVE_FORCES"] == market
    assert groups["PESTEL"] == market
    assert groups["MARKET_SIZING"] == market
    assert groups["GTM_STRATEGY"] == market
    assert groups["THREE_CS"] == market
    assert groups["PRE_MORTEM"] == risk
    assert groups["REGULATORY"] == risk
    assert groups["RISK_REGISTER"] == risk
    assert groups["INVERSION"] == risk
    assert ANALYSIS_GROUPS == (refinement, capability, market, risk)


def test_every_selectable_analysis_action_is_grouped():
    """BUG.102 ratchet: anything offered as a Secondary analysis button
    must carry a canonical group. BUILD_REVIEW and BUILD_AUDIT are
    lifecycle-routed (Key steps / Build tab), never selection buttons, so
    they are exempt."""
    for action in list_actions():
        if action["category"] != "analysis" or action["key"] in (
            "BUILD_REVIEW",
            "BUILD_AUDIT",
        ):
            continue
        assert action.get("group") in ANALYSIS_GROUPS, action["key"]


def test_known_actions_resolve_by_key():
    assert get_action("prd_doc")["category"] == "action"
    assert get_action("pestel")["category"] == "analysis"
    assert get_action("NOT_A_REAL_ACTION") is None
