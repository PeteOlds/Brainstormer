"""Render a stored DESIGN_DOC result into a compact build contract.

Pure formatting only: no database or network access. The typed ``*_specs``
arrays are authoritative when present; legacy flat strings are used for older
documents. Output is capped so a long design cannot crowd out the rest of the
BUILD_CODE supporting material.
"""

from typing import Any

import structlog

logger = structlog.get_logger()

DEFAULT_MAX_CHARS = 6000


def _lines(items: Any, key: str) -> list[dict]:
    if not isinstance(items, list):
        return []
    return [
        item
        for item in items
        if isinstance(item, dict) and str(item.get(key, "")).strip()
    ]


def _join(values: Any) -> str:
    if not isinstance(values, list):
        return ""
    return ", ".join(str(v).strip() for v in values if str(v).strip())


def render_design_contract(
    result_data: dict | None, max_chars: int = DEFAULT_MAX_CHARS
) -> str:
    """Return a plain-text contract for the BUILD_CODE prompt, or ''."""
    if not isinstance(result_data, dict):
        return ""

    sections: list[str] = []

    architecture = str(result_data.get("architecture") or "").strip()
    if architecture:
        sections.append("Architecture:\n" + architecture)

    screen_specs = _lines(result_data.get("screen_specs"), "name")
    if screen_specs:
        lines = []
        for spec in screen_specs:
            name = str(spec["name"]).strip()
            purpose = str(spec.get("purpose") or "").strip()
            line = f"- {name}: {purpose}" if purpose else f"- {name}"
            lines.append(line)
            components = _join(spec.get("components"))
            states = _join(spec.get("states"))
            if components:
                lines.append(f"  components: {components}")
            if states:
                lines.append(f"  states: {states}")
        sections.append("Screens:\n" + "\n".join(lines))
    elif str(result_data.get("screens") or "").strip():
        sections.append("Screens:\n" + str(result_data["screens"]).strip())

    entity_specs = _lines(result_data.get("entity_specs"), "name")
    if entity_specs:
        lines = []
        for spec in entity_specs:
            name = str(spec["name"]).strip()
            fields = _join(spec.get("fields"))
            lines.append(f"- {name}: {fields}" if fields else f"- {name}")
            relationships = str(spec.get("relationships") or "").strip()
            if relationships:
                lines.append(f"  relationships: {relationships}")
        sections.append("Data model:\n" + "\n".join(lines))
    elif str(result_data.get("data_model") or "").strip():
        sections.append("Data model:\n" + str(result_data["data_model"]).strip())

    endpoint_specs = [
        item
        for item in (result_data.get("endpoint_specs") or [])
        if isinstance(item, dict)
        and str(item.get("method") or "").strip()
        and str(item.get("path") or "").strip()
    ]
    if endpoint_specs:
        lines = []
        for spec in endpoint_specs:
            method = str(spec["method"]).strip().upper()
            path = str(spec["path"]).strip()
            lines.append(f"- {method} {path}")
            for key in ("request", "response", "auth"):
                value = str(spec.get(key) or "").strip()
                if value:
                    lines.append(f"  {key}: {value}")
        sections.append("API contracts:\n" + "\n".join(lines))
    elif str(result_data.get("api_contracts") or "").strip():
        sections.append("API contracts:\n" + str(result_data["api_contracts"]).strip())

    build_notes = str(result_data.get("build_notes") or "").strip()
    if build_notes:
        sections.append("Build notes:\n" + build_notes)

    # REQ.144: a Design that describes screens/endpoints (or carries user
    # stories) but has no typed specs cannot be contract-enforced at build
    # time (REQ.142). Surface the gap in the log; never block the render.
    if not screen_specs or not endpoint_specs:
        screens_prose = bool(str(result_data.get("screens") or "").strip())
        api_prose = bool(str(result_data.get("api_contracts") or "").strip())
        has_stories = bool(result_data.get("user_stories"))
        if screens_prose or api_prose or has_stories:
            missing = []
            if not screen_specs:
                missing.append("screen_specs")
            if not endpoint_specs:
                missing.append("endpoint_specs")
            logger.warning(
                "design_contract_untyped",
                missing=missing,
                screens_prose=screens_prose,
                api_prose=api_prose,
                user_stories=has_stories,
            )

    # REQ.150: file-level slice plan and explicit non-goals bound the coding turn.
    plan_lines = _slice_plan_lines(result_data)
    if plan_lines:
        sections.append("### Slice plan\n" + "\n".join(plan_lines))
    non_goals = [
        " ".join(str(item).split())[:160]
        for item in (result_data.get("non_goals") or [])
        if isinstance(item, str) and str(item).strip()
    ][:8]
    if non_goals:
        sections.append("### Non-goals\n" + "\n".join(f"- {g}" for g in non_goals))

    questions = result_data.get("open_questions")
    if isinstance(questions, list) and questions:
        lines = [f"- {str(q).strip()}" for q in questions if str(q).strip()]
        if lines:
            sections.append("Open questions:\n" + "\n".join(lines))

    text = "\n\n".join(sections)
    if len(text) <= max_chars:
        return text
    return text[: max(0, max_chars - 40)] + "\n\n[...design contract truncated...]"


def _slice_plan_lines(result_data: dict | None, limit: int = 15) -> list[str]:
    """Compact, capped lines for typed ``file_plan`` entries."""
    if not isinstance(result_data, dict):
        return []
    plan = result_data.get("file_plan") or []
    if not isinstance(plan, list):
        return []
    lines: list[str] = []
    for item in plan[:limit]:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "").strip()
        if not path:
            continue
        action = str(item.get("action") or "modify").strip().lower()
        purpose = " ".join(str(item.get("purpose") or "").split())[:120]
        lines.append(f"- {action}: {path}" + (f" — {purpose}" if purpose else ""))
    return lines


def render_compact_contract(
    result_data: dict | None, max_lines: int = 26, max_chars: int = 1600
) -> str:
    """Short authoritative contract for a generated app's AGENTS.md.

    Uses the typed ``*_specs`` with legacy string fallbacks, capped so the
    file stays readable (~80 lines total with stack, commands and invariants).
    """
    if not isinstance(result_data, dict):
        return ""
    lines: list[str] = []

    screens = _lines(result_data.get("screen_specs"), "name")
    if screens:
        lines.append("Screens:")
        for spec in screens[:12]:
            name = str(spec["name"]).strip()
            purpose = str(spec.get("purpose") or "").strip()
            lines.append(f"- {name}: {purpose}" if purpose else f"- {name}")
    elif str(result_data.get("screens") or "").strip():
        lines.append("Screens: " + " ".join(str(result_data["screens"]).split())[:200])

    entities = _lines(result_data.get("entity_specs"), "name")
    if entities:
        lines.append("Data model:")
        for spec in entities[:10]:
            name = str(spec["name"]).strip()
            fields = _join(spec.get("fields"))
            lines.append(f"- {name}: {fields}" if fields else f"- {name}")
    elif str(result_data.get("data_model") or "").strip():
        lines.append(
            "Data model: " + " ".join(str(result_data["data_model"]).split())[:200]
        )

    endpoints = [
        item
        for item in (result_data.get("endpoint_specs") or [])
        if isinstance(item, dict)
        and str(item.get("method") or "").strip()
        and str(item.get("path") or "").strip()
    ]
    if endpoints:
        lines.append("API contracts:")
        for spec in endpoints[:14]:
            lines.append(
                f"- {str(spec['method']).strip().upper()} {str(spec['path']).strip()}"
            )
    elif str(result_data.get("api_contracts") or "").strip():
        lines.append(
            "API contracts: "
            + " ".join(str(result_data["api_contracts"]).split())[:200]
        )

    plan = _slice_plan_lines(result_data, limit=8)
    if plan:
        lines.append("Slice plan:")
        lines.extend(plan)
    non_goals = [
        " ".join(str(item).split())[:120]
        for item in (result_data.get("non_goals") or [])
        if isinstance(item, str) and str(item).strip()
    ][:4]
    if non_goals:
        lines.append("Non-goals: " + "; ".join(non_goals))

    capped = "\n".join(lines[:max_lines])
    if len(capped) > max_chars:
        capped = capped[:max_chars].rstrip() + "\n[...contract truncated...]"
    return capped
