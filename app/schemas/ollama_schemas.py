import json
import re
from enum import Enum
from json import JSONDecodeError
from typing import Any, List, Literal, get_args, get_origin

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator


class Verdict(str, Enum):
    RECOMMENDED = "RECOMMENDED"
    PROCEED_WITH_CAUTION = "PROCEED WITH Caution"
    HIGH_RISK = "HIGH RISK"


class RefineOutput(BaseModel):
    """Structured Refined Idea snapshot delivered on the user's stop signal."""

    elevator_pitch: str = Field(..., min_length=10, max_length=500)
    target_audience: str = Field(..., min_length=5, max_length=500)
    core_value_proposition: str = Field(..., min_length=10, max_length=1000)
    monetization_strategy: str = Field(..., min_length=5, max_length=600)


class Competitor(BaseModel):
    # Defaults (not required): small models often omit fields or return
    # partial objects — a partial analysis beats a FAILED run.
    name: str = ""
    description: str = ""
    advantage_over_idea: str = ""


class CompetitorsOutput(BaseModel):
    direct_competitors: List[Competitor] = Field(default_factory=list)
    indirect_competitors: List[str] = Field(default_factory=list)
    differentiator: str = ""
    barriers_to_entry: List[str] = Field(default_factory=list)


class FeasibilityScore(BaseModel):
    score: int = Field(..., ge=1, le=10)
    reasoning: str


class FeasibilityOutput(BaseModel):
    overall_score: float = Field(..., ge=1.0, le=10.0)
    scores: dict[str, FeasibilityScore]
    verdict: Verdict


class FiveForcesOutput(BaseModel):
    """Porter's Five Forces — flat strings/lists only: nested objects
    garble on small models (see: COMPETITORS validation failures)."""

    competitive_rivalry: str = Field(..., min_length=20)
    threat_of_substitutes: str = Field(..., min_length=20)
    threat_of_new_entrants: str = Field(..., min_length=20)
    bargaining_power_of_buyers: str = Field(..., min_length=20)
    bargaining_power_of_suppliers: str = Field(..., min_length=20)
    market_attractiveness: str = Field(..., min_length=10)
    primary_risks: List[str]
    recommendations: List[str]


class PestelOutput(BaseModel):
    """PESTEL analysis — same flat-shape rule as FiveForcesOutput."""

    political: str = Field(..., min_length=20)
    economic: str = Field(..., min_length=20)
    social: str = Field(..., min_length=20)
    technological: str = Field(..., min_length=20)
    environmental: str = Field(..., min_length=20)
    legal: str = Field(..., min_length=20)
    opportunities: List[str]
    threats: List[str]
    recommendations: List[str]


def _flatten_bullet_item(item: Any) -> str:
    """One bullet from a string, or a flattened dict (live models return
    persona/requirement objects where strings were asked for — BUG.108
    probe: `user_personas: [{Persona: …, …}]` failed List[str])."""
    if isinstance(item, dict):
        parts: List[str] = []
        for v in item.values():
            if isinstance(v, list):
                parts.extend(str(x) for x in v if x)
            elif v:
                parts.append(str(v))
        return ". ".join(parts).strip()
    return str(item)


def _coerce_text(value: Any) -> str:
    """Coerce a prose field (BUG.109): dicts/lists from small models are
    flattened to text instead of failing the whole run."""
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, dict):
        return _flatten_bullet_item(value)
    if isinstance(value, list):
        return ". ".join(t for t in (_flatten_bullet_item(v) for v in value) if t)
    return str(value)


def _coerce_bullets(value: Any) -> Any:
    """Accept legacy prose strings where structured bullet lists are now
    expected (BUG.108): split prose into cleaned bullet lines so a model
    replying in the old shape still validates."""
    if isinstance(value, list):
        return [_flatten_bullet_item(item) for item in value]
    if isinstance(value, str):
        lines = []
        for line in value.splitlines():
            cleaned = re.sub(r"^\s*(?:[-•*]\s+|\d+[.)]\s+)", "", line).strip()
            if cleaned:
                lines.append(cleaned)
        return lines or [value.strip()] if value.strip() else []
    return value


class PrdScope(BaseModel):
    """MVP scope split, mirroring the User Stories readability goal."""

    must_have: List[str] = Field(default_factory=list)
    nice_to_have: List[str] = Field(default_factory=list)


class PrdRequirement(BaseModel):
    """One functional requirement — same shape as a UserStory (BUG.108)."""

    id: str = ""
    title: str = ""
    description: str = ""
    acceptance_criteria: List[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _alias_keys(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        out = dict(value)
        aliases = {
            "title": ("name", "heading", "requirement_title"),
            "description": ("text", "body", "requirement", "detail", "details"),
            "acceptance_criteria": ("criteria", "acceptanceCriteria"),
            "id": ("number", "reference", "ref"),
        }
        for canonical, keys in aliases.items():
            if not out.get(canonical):
                for key in keys:
                    if out.get(key):
                        out[canonical] = out[key]
                        break
        return out

    @field_validator("acceptance_criteria", mode="before")
    @classmethod
    def _coerce_criteria(cls, value: Any) -> Any:
        return _coerce_bullets(value)


class PrdOutput(BaseModel):
    """PRD document — structured sections plus capped open questions.

    BUG.108: sections are bullet lists / typed items (like User Stories)
    instead of prose blobs. Legacy string shapes are coerced by the
    validators below so older model replies still validate.
    """

    executive_summary: str = Field(..., min_length=20)
    user_personas: List[str] = Field(..., min_length=1)
    product_scope: PrdScope = Field(default_factory=PrdScope)
    functional_requirements: List[PrdRequirement] = Field(..., min_length=1)
    non_functional_requirements: List[str] = Field(..., min_length=1)
    ux_guidelines: List[str] = Field(..., min_length=1)
    assumptions_risks: List[str] = Field(..., min_length=1)
    open_questions: List[str] = Field(default_factory=list, max_length=5)

    @field_validator(
        "user_personas",
        "non_functional_requirements",
        "ux_guidelines",
        "assumptions_risks",
        mode="before",
    )
    @classmethod
    def _coerce_bullet_fields(cls, value: Any) -> Any:
        return _coerce_bullets(value)

    @field_validator("product_scope", mode="before")
    @classmethod
    def _coerce_scope(cls, value: Any) -> Any:
        if isinstance(value, str):
            return {"must_have": _coerce_bullets(value), "nice_to_have": []}
        if isinstance(value, dict):
            lowered = {
                str(k).lower().replace("-", "_").replace(" ", "_"): v
                for k, v in value.items()
            }
            return {
                "must_have": _coerce_bullets(
                    lowered.get("must_have")
                    or lowered.get("must")
                    or lowered.get("mvp")
                    or []
                ),
                "nice_to_have": _coerce_bullets(
                    lowered.get("nice_to_have")
                    or lowered.get("future")
                    or lowered.get("later")
                    or []
                ),
            }
        return value

    @field_validator("functional_requirements", mode="before")
    @classmethod
    def _coerce_requirements(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [
                {"title": "", "description": line, "acceptance_criteria": []}
                for line in _coerce_bullets(value)
            ]
        if isinstance(value, list):
            coerced = []
            for item in value:
                if isinstance(item, str):
                    coerced.append(
                        {"title": "", "description": item, "acceptance_criteria": []}
                    )
                else:
                    coerced.append(item)
            return coerced
        return value


class ScreenSpec(BaseModel):
    """One screen/component in the typed design contract."""

    name: str = Field(..., min_length=1, max_length=120)
    purpose: str = ""
    components: List[str] = Field(default_factory=list)
    states: List[str] = Field(default_factory=list)


class EntitySpec(BaseModel):
    """One data entity in the typed design contract."""

    name: str = Field(..., min_length=1, max_length=120)
    fields: List[str] = Field(default_factory=list)
    relationships: str = ""


class EndpointSpec(BaseModel):
    """One API endpoint in the typed design contract."""

    method: str = Field(..., min_length=2, max_length=10)
    path: str = Field(..., min_length=1, max_length=200)
    request: str = ""
    response: str = ""
    auth: str = ""


def screens_to_text(specs: List[ScreenSpec]) -> str:
    lines = []
    for s in specs:
        lines.append(f"- {s.name}: {s.purpose}".rstrip(": "))
        if s.components:
            lines.append("  components: " + ", ".join(s.components))
        if s.states:
            lines.append("  states: " + ", ".join(s.states))
    return "\n".join(lines)


def entities_to_text(specs: List[EntitySpec]) -> str:
    lines = []
    for e in specs:
        lines.append(f"- {e.name}: {', '.join(e.fields)}".rstrip(": "))
        if e.relationships:
            lines.append(f"  relationships: {e.relationships}")
    return "\n".join(lines)


def endpoints_to_text(specs: List[EndpointSpec]) -> str:
    lines = []
    for e in specs:
        lines.append(f"- {e.method.upper()} {e.path}")
        if e.request:
            lines.append(f"  request: {e.request}")
        if e.response:
            lines.append(f"  response: {e.response}")
        if e.auth:
            lines.append(f"  auth: {e.auth}")
    return "\n".join(lines)


class FilePlanEntry(BaseModel):
    """One file an incremental slice intends to create or modify (REQ.150)."""

    path: str = Field(..., min_length=1, max_length=200)
    action: str = Field(default="modify")  # "create" or "modify"
    purpose: str = Field(default="", max_length=240)


class DesignDocOutput(BaseModel):
    """Design document — build-ready blueprint derived from the PRD.

    The original flat string sections remain authoritative for stored
    documents and existing views. ``*_specs`` add typed arrays so a local
    model can hand the code-generation turn a compact, structured contract.
    When the model emits only the arrays, the flat summaries are filled in
    automatically so nothing downstream needs changing.
    """

    architecture: str = Field(default="", min_length=20)
    screens: str = Field(default="", min_length=20)
    data_model: str = Field(default="", min_length=20)
    api_contracts: str = Field(default="", min_length=20)
    build_notes: str = Field(default="", min_length=20)
    open_questions: List[str] = Field(default_factory=list, max_length=5)
    screen_specs: List[ScreenSpec] = Field(default_factory=list, max_length=20)
    entity_specs: List[EntitySpec] = Field(default_factory=list, max_length=20)
    endpoint_specs: List[EndpointSpec] = Field(default_factory=list, max_length=30)
    # REQ.150: optional slice boundary, legacy-safe (defaults empty).
    file_plan: List[FilePlanEntry] = Field(default_factory=list, max_length=15)
    non_goals: List[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _sync_legacy_summaries(self):
        if not self.screens and self.screen_specs:
            self.screens = screens_to_text(self.screen_specs)
        if not self.data_model and self.entity_specs:
            self.data_model = entities_to_text(self.entity_specs)
        if not self.api_contracts and self.endpoint_specs:
            self.api_contracts = endpoints_to_text(self.endpoint_specs)
        return self


class BuildReviewOutput(BaseModel):
    """Post-build review: what shipped, gaps and what to do next.

    Flat lists of short strings suit local models better than nested objects.
    Each entry should read "Short title — one-line rationale".
    """

    summary: str = Field(..., min_length=20)
    scope: str = Field(default="")
    strengths: List[str] = Field(default_factory=list, max_length=10)
    gaps: List[str] = Field(default_factory=list, max_length=10)
    suggested_features: List[str] = Field(default_factory=list, max_length=10)
    approach_suggestions: List[str] = Field(default_factory=list, max_length=10)
    risks: List[str] = Field(default_factory=list, max_length=10)
    open_questions: List[str] = Field(default_factory=list, max_length=5)


class VrioOutput(BaseModel):
    """VRIO Framework — 4 criteria + 5-tier classification + recommendations."""

    value: str = Field(..., min_length=3)
    rarity: str = Field(..., min_length=2)
    imitability: str = Field(..., min_length=2)
    organization: str = Field(..., min_length=2)
    competitive_implication: str = Field(..., min_length=10)
    recommendations: List[str]


class ThreeCsOutput(BaseModel):
    """3Cs Strategic Analysis — Customer, Competitor, Company + alignment + recommendations."""

    customer: str = Field(..., min_length=20)
    competitor: str = Field(..., min_length=20)
    company: str = Field(..., min_length=20)
    alignment_summary: str = Field(..., min_length=20)
    recommendations: List[str]


class MarketSizingOutput(BaseModel):
    """Market Sizing — TAM/SAM/SOM with formulas and assumptions."""

    tam: str = Field(..., min_length=20)
    sam: str = Field(..., min_length=20)
    som: str = Field(..., min_length=20)
    summary_table: str = Field(..., min_length=20)
    key_assumptions: List[str]


class BusinessModelCanvasOutput(BaseModel):
    """Business Model Canvas — 9 blocks + vulnerabilities + validation experiments."""

    value_propositions: str = Field(..., min_length=20)
    customer_segments: str = Field(..., min_length=20)
    channels: str = Field(..., min_length=20)
    customer_relationships: str = Field(..., min_length=20)
    revenue_streams: str = Field(..., min_length=20)
    key_resources: str = Field(..., min_length=20)
    key_activities: str = Field(..., min_length=20)
    key_partnerships: str = Field(..., min_length=20)
    cost_structure: str = Field(..., min_length=20)
    strategic_vulnerabilities: List[str]
    validation_experiments: List[str]


class UnitEconomicsOutput(BaseModel):
    """Unit Economics & Financial Modeling — CAC, ARPU/AOV, margins, LTV, LTV:CAC, payback, burn/break-even, sensitivity."""

    cac: str = Field(..., min_length=20)
    arpu_aov: str = Field(..., min_length=20)
    gross_margin: str = Field(..., min_length=20)
    ltv: str = Field(..., min_length=20)
    ltv_cac_ratio: str = Field(..., min_length=20)
    cac_payback: str = Field(..., min_length=20)
    burn_break_even: str = Field(..., min_length=20)
    sensitivity: str = Field(..., min_length=20)


class HypothesisTestOutput(BaseModel):
    """Hypothesis Test — Assumptions matrix + hypotheses + experiments + roadmap."""

    assumptions_matrix: str = Field(..., min_length=20)
    hypotheses: List[str] = Field(default_factory=list)
    experiments: List[str] = Field(default_factory=list)
    roadmap_phases: List[str] = Field(default_factory=list)

    @field_validator("assumptions_matrix", mode="before")
    @classmethod
    def _coerce_matrix(cls, value: Any) -> Any:
        return _coerce_text(value)

    @field_validator("hypotheses", "experiments", "roadmap_phases", mode="before")
    @classmethod
    def _coerce_lists(cls, value: Any) -> Any:
        return _coerce_bullets(value)


class GtmStrategyOutput(BaseModel):
    """GTM Execution Strategy — 6 pillars + AARRR metrics + launch roadmap."""

    market_segmentation: str = Field(..., min_length=20)
    value_proposition: str = Field(..., min_length=20)
    pricing_packaging: str = Field(..., min_length=20)
    acquisition_channels: str = Field(..., min_length=20)
    marketing_launch_plan: str = Field(..., min_length=20)
    success_metrics: str = Field(..., min_length=20)
    launch_roadmap: List[str] = Field(default_factory=list)

    @field_validator(
        "market_segmentation",
        "value_proposition",
        "pricing_packaging",
        "acquisition_channels",
        "marketing_launch_plan",
        "success_metrics",
        mode="before",
    )
    @classmethod
    def _coerce_prose(cls, value: Any) -> Any:
        return _coerce_text(value)

    @field_validator("launch_roadmap", mode="before")
    @classmethod
    def _coerce_roadmap(cls, value: Any) -> Any:
        return _coerce_bullets(value)


BUILD_MAX_FILES = 25
BUILD_MAX_FILE_CHARS = 15000
BUILD_MAX_TOTAL_CHARS = 60000
BUILD_MAX_TESTS = 12

# Mirrors app.models.idea_test.TestType without importing models into the
# schema layer.
BUILD_TEST_TYPES = ("unit", "integration", "e2e", "manual", "performance")


class BuildTest(BaseModel):
    """One verification check a reviewer should perform on the build.

    These become Test-tab rows on a successful write. They are checks, not
    executed tests: the tab records what was verified and the outcome.
    """

    name: str = Field(..., min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    test_type: str = "e2e"

    @field_validator("test_type", mode="before")
    @classmethod
    def _known_type(cls, value) -> str:
        v = str(value or "e2e").strip().lower()
        return v if v in BUILD_TEST_TYPES else "e2e"


class BuildFile(BaseModel):
    """One generated source file: repo-relative path + full content."""

    path: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=BUILD_MAX_FILE_CHARS)

    @field_validator("path")
    @classmethod
    def _safe_relative_path(cls, value: str) -> str:
        # Absolute paths, home/drive prefixes and escapes are rejected
        # outright (never silently rewritten); "./" and "\" separators
        # are normalized.
        raw = str(value)
        if (
            not raw.strip()
            or raw.strip().startswith("/")
            or raw.strip().startswith("~")
            or (len(raw.strip()) >= 2 and raw.strip()[1] == ":")
        ):
            raise ValueError(f"unsafe file path: {value!r}")
        cleaned = raw.replace("\\", "/").strip()
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        parts = [p for p in cleaned.split("/") if p not in ("", ".")]
        if not parts or any(p == ".." for p in parts):
            raise ValueError(f"unsafe file path: {value!r}")
        return "/".join(parts)


class BuildCodeOutput(BaseModel):
    """Code build manifest: files to write, plus write-state tracking.

    The first (preview) version carries ``written=False``; the confirm run
    writes the stored manifest and appends a version with ``written=True``.
    """

    summary: str = Field(..., min_length=20)
    files: List[BuildFile] = Field(..., min_length=1, max_length=BUILD_MAX_FILES)
    # BUG.198: agentic worktree slices may remove a file from the target.
    deleted_paths: List[str] = Field(default_factory=list)

    @field_validator("deleted_paths", mode="before")
    @classmethod
    def _safe_deleted_paths(cls, value):
        if not isinstance(value, list):
            return []
        out = []
        for item in value[:BUILD_MAX_FILES]:
            try:
                out.append(
                    BuildFile.model_validate({"path": item, "content": "x"}).path
                )
            except Exception:
                continue
        return out

    @field_validator("files", mode="before")
    @classmethod
    def _coerce_file_entries(cls, value):
        """BUG.123: small models emit non-object file entries; coerce a
        string into content with a derived path, drop clearly invalid
        entries instead of failing the whole manifest."""
        if not isinstance(value, list):
            return value
        result = []
        for index, entry in enumerate(value):
            if isinstance(entry, dict):
                result.append(entry)
            elif isinstance(entry, str) and entry.strip():
                result.append({"path": f"src/file_{index + 1}.txt", "content": entry})
            # other shapes are dropped; if none remain, min_length fails
        return result

    # Checks a reviewer should perform once the build is written. The task
    # keeps these (and adds deterministic ones) as Test-tab rows; older
    # manifests without the key still validate.
    tests: List[BuildTest] = Field(default_factory=list, max_length=BUILD_MAX_TESTS)
    written: bool = False
    build_stage: int | None = None
    target_name: str | None = None
    # Absolute server-side target root, set by the task (not the model) so
    # run instructions can ship copy/pasteable `cd "<path>" && ...` commands.
    target_path: str | None = None
    # Host-side twin of target_path (same machine users paste into), for
    # the same commands. Falls back to target_path when unmapped.
    target_host_path: str | None = None
    # Server-derived, verified runbook ({setup, run, workdir}): fully
    # rendered paste-and-run commands (host paths, venv setup, resolved
    # working directory). The UI prefers these over the raw model fields.
    runbook: dict | None = None
    write_report: List[str] = Field(default_factory=list)

    # --- Runtime / deployment info (populated by the task from generated code) ---
    # How to start the application
    start_command: str | None = None
    # URL where the application will be accessible (e.g., "http://localhost:3000")
    app_url: str | None = None
    # Port the application listens on (host side: what the user opens)
    port: int | None = None
    # Port the manifest originally asked for, when allocation moved it.
    port_requested: int | None = None
    # True when the requested port was busy and a free one was allocated.
    port_changed: bool = False
    # Human UI URL when the build ships a separate frontend/dashboard
    # (e.g. a compose `frontend` service): Open points here, not at the
    # API above (which stays the health-check target). None for
    # single-service builds.
    frontend_url: str | None = None
    # Frontend host port (what the user opens), when one was detected.
    frontend_port: int | None = None
    # Credentials for initial login (if applicable)
    credentials: dict | None = None
    # Docker image name if containerized
    docker_image: str | None = None
    # Docker Compose file path (relative to target root)
    docker_compose_file: str | None = None
    # Additional notes for the user (how to access, default credentials, etc.)
    run_notes: str | None = None

    @model_validator(mode="after")
    def _cap_total_size(self):
        total = sum(len(f.content) for f in self.files)
        if total > BUILD_MAX_TOTAL_CHARS:
            raise ValueError(
                f"manifest too large: {total} chars (max {BUILD_MAX_TOTAL_CHARS})"
            )
        return self


class UserStory(BaseModel):
    id: str = ""
    number: str = ""
    title: str = ""
    as_a: str = ""
    i_want: str = ""
    so_that: str = ""
    acceptance_criteria: List[str] = Field(default_factory=list)


class RegulatoryOutput(BaseModel):
    """Regulatory/IP/Compliance Check — compliance areas, IP notes, counsel questions."""

    compliance_areas: List[str] = Field(default_factory=list, max_length=10)
    ip_notes: List[str] = Field(default_factory=list, max_length=10)
    counsel_questions: List[str] = Field(default_factory=list, max_length=10)

    @field_validator("compliance_areas", "ip_notes", "counsel_questions", mode="before")
    @classmethod
    def _coerce_lists(cls, value: Any) -> Any:
        return _coerce_bullets(value)


class SwotOutput(BaseModel):
    """SWOT — Strengths, Weaknesses, Opportunities, Threats + strategic insights."""

    strengths: List[str] = Field(default_factory=list, max_length=10)
    weaknesses: List[str] = Field(default_factory=list, max_length=10)
    opportunities: List[str] = Field(default_factory=list, max_length=10)
    threats: List[str] = Field(default_factory=list, max_length=10)
    strategic_insights: List[str] = Field(default_factory=list, max_length=3)

    @field_validator(
        "strengths",
        "weaknesses",
        "opportunities",
        "threats",
        "strategic_insights",
        mode="before",
    )
    @classmethod
    def _coerce_lists(cls, value: Any) -> Any:
        return _coerce_bullets(value)


class RiskRegisterEntry(BaseModel):
    """One risk: likelihood, impact, early warning, mitigation, contingency + owner."""

    likelihood: str = ""
    impact: str = ""
    early_warning: str = ""
    mitigation: str = ""
    contingency: str = ""
    owner: str = ""

    @model_validator(mode="before")
    @classmethod
    def _from_string(cls, value: Any) -> Any:
        # A bare string risk entry: keep its text visible as the
        # mitigation rather than failing the whole run (BUG.109).
        if isinstance(value, str):
            return {"mitigation": value}
        return value

    @field_validator(
        "likelihood",
        "impact",
        "early_warning",
        "mitigation",
        "contingency",
        "owner",
        mode="before",
    )
    @classmethod
    def _coerce_text_fields(cls, value: Any) -> Any:
        return _coerce_text(value)


class RiskRegisterOutput(BaseModel):
    """Risk Register & Mitigation Matrix — risk entries."""

    risks: List[RiskRegisterEntry] = Field(default_factory=list, max_length=20)


class UserStoriesOutput(BaseModel):
    """Gherkin user stories with acceptance criteria."""

    stories: List[UserStory] = Field(default_factory=list)


class ValuePropositionCanvasOutput(BaseModel):
    """Value Proposition Canvas — customer profile, value map, fit."""

    customer_profile: str = Field(..., min_length=20)
    jobs_pains_gains: str = Field(..., min_length=20)
    value_map: str = Field(..., min_length=20)
    strongest_fit: str = Field(..., min_length=20)
    mismatches: List[str] = Field(default_factory=list, max_length=10)

    @field_validator(
        "customer_profile",
        "jobs_pains_gains",
        "value_map",
        "strongest_fit",
        mode="before",
    )
    @classmethod
    def _coerce_prose(cls, value: Any) -> Any:
        return _coerce_text(value)

    @field_validator("mismatches", mode="before")
    @classmethod
    def _coerce_mismatches(cls, value: Any) -> Any:
        return _coerce_bullets(value)


class PreMortemOutput(BaseModel):
    """18-month autopsy: blunt causes, timeline and interventions."""

    cause_of_death: str = ""
    time_of_death: str = ""
    blind_spot: str = ""
    timeline: List[str] = Field(default_factory=list)
    failure_vectors: List[str] = Field(default_factory=list)
    tripwires: List[str] = Field(default_factory=list)
    scope_cuts: List[str] = Field(default_factory=list)
    go_no_go_experiment: str = ""


class InversionOutput(BaseModel):
    """Guaranteed-failure audit and non-negotiable guardrails."""

    failure_conditions: List[str] = Field(default_factory=list)
    collision_audit: List[str] = Field(default_factory=list)
    perverse_incentives: List[str] = Field(default_factory=list)
    guardrails: List[str] = Field(default_factory=list)


class MomTestOutput(BaseModel):
    """Customer discovery critique built on past behaviour."""

    hidden_assumptions: List[str] = Field(default_factory=list)
    interview_questions: List[str] = Field(default_factory=list)
    trap_questions: List[str] = Field(default_factory=list)
    red_flags: List[str] = Field(default_factory=list)
    green_lights: List[str] = Field(default_factory=list)


class BuildAuditOutput(BaseModel):
    """Fresh-context read-only diff review before a build is written (REQ.151)."""

    verdict: Literal["pass", "warn", "block"] = "warn"
    regressions: List[str] = Field(default_factory=list, max_length=8)
    hazards: List[str] = Field(default_factory=list, max_length=8)
    test_gaps: List[str] = Field(default_factory=list, max_length=8)
    summary: str = Field(default="", max_length=600)


# Action type to schema mapping
_ACTION_SCHEMAS = {
    "REFINE": RefineOutput,
    "COMPETITORS": CompetitorsOutput,
    "FEASIBILITY_SCORE": FeasibilityOutput,
    "FIVE_FORCES": FiveForcesOutput,
    "PESTEL": PestelOutput,
    "PRD_DOC": PrdOutput,
    "DESIGN_DOC": DesignDocOutput,
    "VRIO": VrioOutput,
    "THREE_CS": ThreeCsOutput,
    "MARKET_SIZING": MarketSizingOutput,
    "BUSINESS_MODEL_CANVAS": BusinessModelCanvasOutput,
    "UNIT_ECONOMICS": UnitEconomicsOutput,
    "HYPOTHESIS_TEST": HypothesisTestOutput,
    "GTM_STRATEGY": GtmStrategyOutput,
    "BUILD_CODE": BuildCodeOutput,
    "BUILD_AUDIT": BuildAuditOutput,
    "BUILD_REVIEW": BuildReviewOutput,
    "PRE_MORTEM": PreMortemOutput,
    "INVERSION": InversionOutput,
    "MOM_TEST": MomTestOutput,
    "USER_STORIES": UserStoriesOutput,
    "VALUE_PROPOSITION_CANVAS": ValuePropositionCanvasOutput,
    "SWOT": SwotOutput,
    "REGULATORY": RegulatoryOutput,
    "RISK_REGISTER": RiskRegisterOutput,
}


def _coerce_scalar_lists(obj, schema):
    """Join list-shaped values into strings where the schema expects str.

    Small models frequently emit arrays (sometimes of junk objects) for
    text fields — e.g. PESTEL `political: [{'_id': ...}]`, Refine
    `elevator_pitch: ['Ollam...']`. Join usable string items; leave the
    value untouched when nothing usable remains so validation still fails
    honestly and the strict-retry path engages.
    """
    if not isinstance(obj, dict):
        return obj
    try:
        fields = schema.model_fields
    except Exception:
        return obj
    for name, field in fields.items():
        if name not in obj:
            continue
        val = obj[name]
        ann = field.annotation
        if ann is str and isinstance(val, list):
            texts = [
                str(v).strip()
                for v in val
                if isinstance(v, (str, int, float)) and str(v).strip()
            ]
            if texts:
                obj[name] = " ".join(texts)
        elif ann is str and isinstance(val, dict):
            # Model emitted an object where text belongs (recorded prod
            # shape: MarketSizing `tam: {'$1.4B ...': '...ue per user...'}`).
            # Join all string leaves; leave untouched if none.
            leaves = []

            def _walk(node):
                if isinstance(node, str) and node.strip():
                    leaves.append(node.strip())
                elif isinstance(node, (int, float)):
                    leaves.append(str(node))
                elif isinstance(node, dict):
                    for k, v in node.items():
                        _walk(k)
                        _walk(v)
                elif isinstance(node, list):
                    for v in node:
                        _walk(v)

            _walk(val)
            if leaves:
                obj[name] = " ".join(leaves)
        elif (
            get_origin(ann) is list
            and get_args(ann) == (str,)
            and isinstance(val, list)
        ):
            strs = [
                str(v).strip()
                for v in val
                if isinstance(v, (str, int, float)) and str(v).strip()
            ]
            if strs != val:
                obj[name] = strs
    return obj


def get_action_schema(action_type: str):
    """Pydantic schema for an action type, or None if unknown."""
    return _ACTION_SCHEMAS.get(action_type)


def extract_json_object(raw: str) -> str:
    """Recover a JSON object/array from fenced or prose-prefixed model output.

    REQ.146: OpenCode models sometimes reply with a sentence before the
    JSON (e.g. ``I'll build the files on... { ... }``). Pydantic's strict
    JSON parser rejects that outright and burns a generation retry. Find
    the first balanced JSON value with ``raw_decode`` and return only it.
    """
    text = str(raw or "").strip()
    if not text:
        return text
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if fenced:
        candidate = fenced.group(1).strip()
        try:
            json.loads(candidate)
            return candidate
        except JSONDecodeError:
            pass
    decoder = json.JSONDecoder()
    for idx, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            value, _ = decoder.raw_decode(text, idx)
        except JSONDecodeError:
            continue
        if isinstance(value, (dict, list)):
            return json.dumps(value)
    return text


def validate_ollama_output(action_type: str, raw_json: str):
    """Validate Ollama JSON output against the appropriate Pydantic schema."""
    schema = _ACTION_SCHEMAS.get(action_type)
    if not schema:
        raise ValueError(
            f"Unknown action type: {action_type}. " f"Known: {sorted(_ACTION_SCHEMAS)}"
        )
    cleaned = extract_json_object(raw_json)
    try:
        return schema.model_validate_json(cleaned)
    except JSONDecodeError:
        # Re-raise as JSONDecodeError so Celery retry logic works
        raise
    except ValidationError as first:
        # One coercion attempt for list-shaped scalars before giving up.
        try:
            coerced = _coerce_scalar_lists(json.loads(cleaned), schema)
            return schema.model_validate(coerced)
        except (ValueError, ValidationError):
            raise first
        except Exception as e:
            # For any other exception, re-raise as JSONDecodeError
            raise JSONDecodeError(str(e), cleaned, 0)
    except Exception as e:
        # For any other exception, re-raise as JSONDecodeError
        raise JSONDecodeError(str(e), cleaned, 0)
