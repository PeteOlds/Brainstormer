"""Adversarial diff audit orchestration (REQ.151).

The reviewer runs as a separate ``BUILD_AUDIT`` action on the ``analysis``
role/queue with a fresh context window: bounded unified diff, Design
Contract (including slice plan and non-goals), USER REQUIREMENTS and the
candidate manifest's generated tests. Its structured verdict is stored on
the current BUILD_CODE preview and shown before the user clicks Write files.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.extensions import db
from app.services.build_review_context import manifest_diff_context
from app.services.design_contract import render_design_contract

MAX_AUDIT_CHARS = 9000


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


DIFF_BUDGET = 4500
CONTRACT_BUDGET = 1500
REQUIREMENTS_BUDGET = 2000
TESTS_BUDGET = 1000


def _cap_section(header: str, body: str, budget: int) -> str:
    if len(body) <= budget:
        return header + body
    marker = "\n[...section truncated...]"
    return header + body[: max(0, budget - len(marker))].rstrip() + marker


def audit_context_for_preview(
    idea: Any, preview_data: dict | None, build_root: str | None
) -> str:
    """Assemble the fresh, bounded context for a BUILD_AUDIT reviewer.

    REQ.156: server-authored scaffold is excluded from the diff and each
    section has its own budget so USER REQUIREMENTS and generated tests
    always survive even when the diff is large.
    """
    from app.models import Comment, SecondaryActionResult
    from app.services.build_opencode_config import SCAFFOLD_FILES

    data = preview_data if isinstance(preview_data, dict) else {}
    sections: list[str] = []
    diff = manifest_diff_context(
        build_root,
        data.get("files") or [],
        max_chars=DIFF_BUDGET,
        exclude_paths=set(SCAFFOLD_FILES) | {"AGENTS.md"},
    )
    sections.append(diff[:DIFF_BUDGET])

    design = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="DESIGN_DOC", is_current=True
    ).first()
    if design is not None:
        contract = render_design_contract(design.result_data)
        if contract:
            sections.append(
                _cap_section("### Design contract\n", contract, CONTRACT_BUDGET)
            )

    requirements = [
        str(c.body or "").strip()
        for c in Comment.query.filter_by(
            idea_id=idea.id,
            is_deleted=False,
            is_ignored=False,
            scope="idea",
        )
        .order_by(Comment.created_at.asc())
        .all()
        if str(c.body or "").strip()
    ]
    if requirements:
        lines = "- " + "\n- ".join(r[:500] for r in requirements[:15])
        sections.append(
            _cap_section("### USER REQUIREMENTS\n", lines, REQUIREMENTS_BUDGET)
        )
    tests = [
        str(t.get("name") or "").strip()
        for t in (data.get("tests") or [])
        if isinstance(t, dict) and str(t.get("name") or "").strip()
    ]
    if tests:
        lines = "- " + "\n- ".join(t for t in tests[:12])
        sections.append(_cap_section("### Generated tests\n", lines, TESTS_BUDGET))
    text = "\n\n".join(sections)
    return text[:MAX_AUDIT_CHARS] if len(text) > MAX_AUDIT_CHARS else text


def store_audit_findings(
    preview_row: Any, audit_data: dict | Any, model: str | None, provider: str | None
) -> dict:
    """Persist structured audit findings on the current BUILD_CODE preview."""
    data = (
        audit_data.model_dump()
        if hasattr(audit_data, "model_dump")
        else dict(audit_data or {})
    )
    findings = {
        "verdict": str(data.get("verdict") or "warn"),
        "regressions": [str(x)[:300] for x in (data.get("regressions") or [])[:8]],
        "hazards": [str(x)[:300] for x in (data.get("hazards") or [])[:8]],
        "test_gaps": [str(x)[:300] for x in (data.get("test_gaps") or [])[:8]],
        "summary": str(data.get("summary") or "")[:600],
        "audited_model": model,
        "audited_provider": provider,
        "checked_at": _now_iso(),
    }
    result = dict(preview_row.result_data or {})
    result["audit_findings"] = findings
    if findings["verdict"] != "block":
        result["audit_blocked"] = False
    preview_row.result_data = result
    db.session.commit()
    return findings


def findings_for_preview(preview_row: Any) -> dict | None:
    if preview_row is None or not isinstance(preview_row.result_data, dict):
        return None
    return preview_row.result_data.get("audit_findings")


def audit_block_reasons(findings: dict | None) -> list[str]:
    """Ordered blockers: regressions, then hazards, then test gaps."""
    if not isinstance(findings, dict):
        return []
    reasons = [f"regression: {item}" for item in findings.get("regressions") or []]
    reasons += [f"hazard: {item}" for item in findings.get("hazards") or []]
    reasons += [f"test gap: {item}" for item in findings.get("test_gaps") or []]
    return reasons or (
        [str(findings.get("summary"))] if findings.get("summary") else []
    )


def enqueue_build_audit(
    idea: Any,
    preview_row: Any,
    build_root: str | None,
    *,
    final: bool = False,
    triggered_by: str = "auto",
) -> Any:
    """Queue a fresh-context BUILD_AUDIT on the analysis role/queue."""
    from app.services.idea_helpers import _enqueue_action

    context = audit_context_for_preview(
        idea, preview_row.result_data if preview_row is not None else {}, build_root
    )
    extra = {
        "audit_context": context,
        "preview_id": str(preview_row.id) if preview_row is not None else None,
        "audit_final": final,
    }
    return _enqueue_action(idea, "BUILD_AUDIT", extra, triggered_by=triggered_by)
