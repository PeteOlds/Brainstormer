"""Registry of follow-up AI actions runnable on existing ideas.

Adding a new action takes four steps, nothing else to touch:
1. Add a prompt template ``app/prompt_templates/<name>.txt`` using the
   ``${ORIGINAL_IDEA_CONTENT}`` placeholder.
2. Add its Pydantic output schema in ``app/schemas/ollama_schemas.py``
   and map the key in ``_ACTION_SCHEMAS`` there.
3. Map the template name in ``get_prompt_template`` in
   ``app/services/prompt_templates.py``.
4. Append one entry to ``ACTION_REGISTRY`` below (plus stage gates in
   ``app/models/lifecycle.py`` + ``app/routes/ideas.py`` + the dashboard
   ``docActionVisible`` if the action is stage-restricted).

``category`` drives the idea detail tab strip: ``action`` entries get their
own lifecycle tab (Brief, Design, Build), everything else shows in the single
Analysis tab. New actions therefore group themselves.

``GET /api/v1/actions`` serves this list, the admin UI renders its
buttons from it, and ``POST /api/v1/ideas/<id>/actions`` validates
against it — so the new action works end to end with no UI changes.
"""

ACTION_REGISTRY = [
    {
        "key": "BUILD_AUDIT",
        "label": "Audit build diff",
        "description": "Read-only adversarial diff review on the analysis role before a build preview is written; reports regressions, hazards and test gaps.",
        "template": "build_audit",
        "category": "analysis",
        "done_label": "Audited",
    },
    {
        "key": "BUILD_REVIEW",
        "label": "Review build",
        "description": "Automatic post-write review of the built app or release, with suggestions for features and approach. Analysis only; writes no files.",
        "template": "build_review",
        "category": "analysis",
        "done_label": "Reviewed",
    },
    {
        "key": "REFINE",
        "label": "Refine Idea",
        "description": "Distill the concept into a 1-paragraph elevator pitch, core target audience, and primary revenue model.",
        "template": "refine",
        "category": "analysis",
        "group": "Idea Refinement & Definition",
        "done_label": "Refined",
    },
    {
        "key": "COMPETITORS",
        "label": "Competitor Analysis",
        "description": "Identify direct and indirect competitors (global and local), key differentiators, and barriers to entry.",
        "template": "competitors",
        "category": "analysis",
        "group": "Market & Competition",
        "done_label": "Analyzed",
    },
    {
        "key": "FEASIBILITY_SCORE",
        "label": "Feasibility Score",
        "description": "Score technical and market feasibility from 1–10 with reasoning and a verdict.",
        "template": "feasibility",
        "category": "analysis",
        "group": "Internal Capability & Business Model Viability",
        "done_label": "Scored",
    },
    {
        "key": "FIVE_FORCES",
        "label": "Five Forces",
        "description": "Porter's Five Forces: rivalry, substitutes, entrants, buyers, suppliers, plus risks and recommendations.",
        "template": "forces",
        "category": "analysis",
        "group": "Market & Competition",
        "done_label": "Assessed",
    },
    {
        "key": "PESTEL",
        "label": "PESTEL",
        "description": "Macro-environment scan: political, economic, social, technological, environmental, legal, plus opportunities, threats and recommendations.",
        "template": "pestel",
        "category": "analysis",
        "group": "Market & Competition",
        "done_label": "Scanned",
    },
    {
        "key": "PRD_DOC",
        "label": "Brief",
        "description": "Full Brief: vision, personas, scope, user stories, NFRs, UX, risks — plus open questions you can answer and rerun.",
        "template": "prd_doc",
        "category": "action",
        "done_label": "Documented",
    },
    {
        "key": "DESIGN_DOC",
        "label": "Design",
        "description": "Build-ready design document from the Brief: architecture, screens and components, data model, API contracts, build notes. Requires an existing Brief and Design stage.",
        "template": "design_doc",
        "category": "action",
        "done_label": "Designed",
    },
    {
        "key": "VRIO",
        "label": "VRIO Framework",
        "description": "VRIO Capability Assessment: Value, Rarity, Imitability, Organization — classify competitive implication and prioritize recommendations.",
        "template": "vrio",
        "category": "analysis",
        "group": "Internal Capability & Business Model Viability",
        "done_label": "Assessed",
    },
    {
        "key": "THREE_CS",
        "label": "3Cs Analysis",
        "description": "3Cs Strategic Analysis: Customer, Competitor, Company — find strategic sweet spot and prioritized recommendations.",
        "template": "three_cs",
        "category": "analysis",
        "group": "Market & Competition",
        "done_label": "Analyzed",
    },
    {
        "key": "MARKET_SIZING",
        "label": "Market Sizing",
        "description": "TAM/SAM/SOM with top-down and bottom-up formulas, filtering criteria, and key risk assumptions.",
        "template": "market_sizing",
        "category": "analysis",
        "group": "Market & Competition",
        "done_label": "Sized",
    },
    {
        "key": "BUSINESS_MODEL_CANVAS",
        "label": "Business Model Canvas",
        "description": "Complete 9-block BMC: value props, segments, channels, relationships, revenue, resources, activities, partnerships, costs — plus vulnerabilities and validation experiments.",
        "template": "business_model_canvas",
        "category": "analysis",
        "group": "Internal Capability & Business Model Viability",
        "done_label": "Mapped",
    },
    {
        "key": "UNIT_ECONOMICS",
        "label": "Unit Economics",
        "description": "Unit economics: CAC, ARPU/AOV, gross margin, LTV, LTV:CAC, CAC payback, burn/break-even and sensitivity.",
        "template": "unit_economics",
        "category": "analysis",
        "group": "Internal Capability & Business Model Viability",
        "done_label": "Analyzed",
    },
    {
        "key": "HYPOTHESIS_TEST",
        "label": "Hypothesis Test",
        "description": "Lean Startup experiment roadmap: risk-ranked assumptions, formal hypotheses, low-cost experiments, phased roadmap with pivot/persevere gates.",
        "template": "hypothesis_test",
        "category": "analysis",
        "group": "Internal Capability & Business Model Viability",
        "done_label": "Designed",
    },
    {
        "key": "GTM_STRATEGY",
        "label": "GTM Strategy",
        "description": "Go-To-Market execution: segmentation, positioning, pricing, channels, launch plan, AARRR metrics — phased roadmap with owners and timelines.",
        "template": "gtm_strategy",
        "category": "analysis",
        "group": "Market & Competition",
        "done_label": "Planned",
    },
    {
        "key": "PRE_MORTEM",
        "label": "Pre-Mortem",
        "description": "18-month autopsy: assume the product failed, then identify the cause, decay timeline and cheap interventions.",
        "template": "pre_mortem",
        "category": "analysis",
        "group": "Negative & Risk",
        "done_label": "Autopsied",
    },
    {
        "key": "INVERSION",
        "label": "Inversion",
        "description": "Reverse-engineer guaranteed failure and audit how closely the idea triggers each trap.",
        "template": "inversion",
        "category": "analysis",
        "group": "Negative & Risk",
        "done_label": "Audited",
    },
    {
        "key": "MOM_TEST",
        "label": "Mom Test",
        "description": "Customer discovery critique: hidden assumptions, past-tense interview script and signal vs noise rubric.",
        "template": "mom_test",
        "category": "analysis",
        "group": "Idea Refinement & Definition",
        "done_label": "Critiqued",
    },
    {
        "key": "USER_STORIES",
        "label": "User stories",
        "description": "Gherkin user stories with Given/When/Then acceptance criteria, versioned and exportable; feeds Design, Build and Tests.",
        "template": "user_stories",
        "category": "analysis",
        "group": "Idea Refinement & Definition",
        "done_label": "Specified",
    },
    {
        "key": "VALUE_PROPOSITION_CANVAS",
        "label": "Value Proposition Canvas",
        "description": "Customer Profile (jobs/pains/gains), Value Map (products, pain relievers, gain creators), strongest fit and mismatches.",
        "template": "value_proposition_canvas",
        "category": "analysis",
        "group": "Idea Refinement & Definition",
        "done_label": "Mapped",
    },
    {
        "key": "SWOT",
        "label": "SWOT Analysis",
        "description": "SWOT: Strengths, Weaknesses, Opportunities, Threats plus 2-3 strategic insights.",
        "template": "swot",
        "category": "analysis",
        "group": "Internal Capability & Business Model Viability",
        "done_label": "Analyzed",
    },
    {
        "key": "REGULATORY",
        "label": "Regulatory/IP Compliance",
        "description": "Regulatory and IP compliance framing plus counsel-verification questions.",
        "template": "regulatory",
        "category": "analysis",
        "group": "Negative & Risk",
        "done_label": "Checked",
    },
    {
        "key": "RISK_REGISTER",
        "label": "Risk Register & Mitigation Matrix",
        "description": "Risk register: likelihood, impact, early warning, mitigation and contingency per risk.",
        "template": "risk_register",
        "category": "analysis",
        "group": "Negative & Risk",
        "done_label": "Mitigated",
    },
    {
        "key": "BUILD_CODE",
        "label": "Build",
        "description": "Implement the Design document as code files in a registered instance target repo: manifest preview first, files written on confirm. Requires a Design doc and Ship stage.",
        "template": "build_code",
        "category": "action",
        "done_label": "Built",
    },
]

# REQ.134: every action declares which capability role runs it. BUILD_CODE
# is the only file-writing action; everything else is analysis prose
# (BUILD_REVIEW included — its deterministic lint/test evidence is free).
for _entry in ACTION_REGISTRY:
    _entry.setdefault(
        "model_role", "code" if _entry["key"] == "BUILD_CODE" else "analysis"
    )

# Canonical Analysis-tab/selection-button group order (BUG.102).
ANALYSIS_GROUPS = (
    "Idea Refinement & Definition",
    "Internal Capability & Business Model Viability",
    "Market & Competition",
    "Negative & Risk",
)

_ACTION_INDEX = {entry["key"]: entry for entry in ACTION_REGISTRY}


def list_actions() -> list:
    """Return registry entries safe for API/UI consumption."""
    return [dict(entry) for entry in ACTION_REGISTRY]


def get_action(action_type: str | None) -> dict | None:
    """Return the registry entry for a key, or None if unknown."""
    if not action_type:
        return None
    return _ACTION_INDEX.get(str(action_type).upper())


def is_known_action(action_type: str | None) -> bool:
    """True when the key names a registered follow-up action."""
    return get_action(action_type) is not None
