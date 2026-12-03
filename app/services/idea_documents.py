"""Versioned, exportable documents attached to an idea.

Generated content is seeded from the stored build manifest and Design doc.
Regeneration updates the current version in place; human edits append a
new version so history is never lost.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.extensions import db

DOC_KINDS = (
    "README",
    "FEATURE_LIST",
    "USER_GUIDE",
    "OPERATOR_GUIDE",
    "API_GUIDE",
    "DATA_MODEL",
)


def _design_context(idea: Any) -> dict:
    from app.models import SecondaryActionResult

    row = SecondaryActionResult.query.filter_by(
        idea_id=idea.id, action_type="DESIGN_DOC", is_current=True
    ).first()
    return (row.result_data or {}) if row is not None else {}


def generated_markdown(idea: Any, kind: str, runbook: dict | None = None) -> str:
    """Bounded Markdown drafted from stored design/build data."""
    design = _design_context(idea)
    runbook = runbook or {}
    title = getattr(idea, "prompt_title", "") or "Application"
    if kind == "README":
        parts = [f"# {title}", "", getattr(idea, "raw_content", "") or ""]
        if design.get("architecture"):
            parts += ["", "## Architecture", str(design["architecture"])[:2000]]
    elif kind == "FEATURE_LIST":
        parts = ["# Feature list", ""]
        for key in ("functional_requirements", "screens", "screen_specs"):
            value = design.get(key)
            if isinstance(value, list):
                parts += [f"- {item}" for item in value[:40] if item]
            elif value:
                parts += ["", f"## {key.replace('_', ' ').title()}", str(value)[:2000]]
    elif kind == "USER_GUIDE":
        parts = [
            "# User guide",
            "",
            str(design.get("screens") or "See the running app.")[:2000],
        ]
        if runbook.get("open_url"):
            parts += ["", f"Open the app: {runbook['open_url']}"]
    elif kind == "OPERATOR_GUIDE":
        parts = ["# Operator guide", ""]
        for key in ("setup_argv", "run_argv", "workdir", "port"):
            value = runbook.get(key)
            if value:
                parts.append(f"- **{key}**: {value}")
    elif kind == "API_GUIDE":
        parts = ["# API guide", ""]
        value = design.get("api_contracts") or design.get("endpoint_specs")
        if isinstance(value, list):
            parts += [f"- {item}" for item in value[:40] if item]
        elif value:
            parts.append(str(value)[:3000])
    elif kind == "DATA_MODEL":
        parts = ["# Data model", ""]
        value = design.get("data_model") or design.get("entity_specs")
        if isinstance(value, list):
            parts += [f"- {item}" for item in value[:40] if item]
        elif value:
            parts.append(str(value)[:3000])
    else:
        parts = [f"# {kind}", ""]
    return "\n".join(str(p) for p in parts).strip()[:6000]


def seed_documents(idea: Any, runbook: dict | None = None) -> int:
    """Create or refresh generated documents. Returns rows touched."""
    from app.models import IdeaDocument

    touched = 0
    now = datetime.now(timezone.utc)
    for kind in DOC_KINDS:
        row = IdeaDocument.query.filter_by(
            idea_id=idea.id, kind=kind, is_current=True
        ).first()
        text = generated_markdown(idea, kind, runbook)
        if row is None:
            db.session.add(
                IdeaDocument(
                    instance_id=idea.instance_id,
                    idea_id=idea.id,
                    kind=kind,
                    version=1,
                    is_current=True,
                    content={"markdown": text},
                    regenerated_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            # Regeneration updates the latest version in place (REQ.052):
            # it must not recreate a document or lose human edits' history.
            row.content = {"markdown": text}
            row.regenerated_at = now
            row.updated_at = now
        touched += 1
    db.session.commit()
    return touched


def stories_markdown(result_data: dict) -> str:
    """Render stored user stories as reviewable Markdown."""
    import re

    lines = ["# User stories", ""]
    for story in (result_data or {}).get("stories") or []:
        if not isinstance(story, dict):
            continue
        number = str(story.get("number") or "").strip()
        if not number:
            digits = re.search(r"\d+", str(story.get("id") or ""))
            number = f"US{int(digits.group(0))}" if digits else "US?"
        lines += [
            f"**{number}:** **As a** {story.get('as_a', '')}  ",
            f"**I want to** {story.get('i_want', '')}  ",
            f"**so that** {story.get('so_that', '')}.",
            "",
        ]
        for index, criterion in enumerate(story.get("acceptance_criteria") or [], 1):
            text = str(criterion).strip()
            label_match = re.match(r"^AC\d+\s*:\s*", text, re.IGNORECASE)
            if label_match:
                text = text[label_match.end() :]
            lines.append(f"- **AC{index}:** {text}")
        lines.append("")
    return "\n".join(lines).strip()


def store_user_stories(idea: Any, result_data: dict) -> bool:
    """Keep the current USER_STORIES document in sync with the action."""
    from app.models import IdeaDocument

    row = IdeaDocument.query.filter_by(
        idea_id=idea.id, kind="USER_STORIES", is_current=True
    ).first()
    content = {
        "markdown": stories_markdown(result_data),
        "stories": result_data.get("stories") or [],
    }
    if row is None:
        db.session.add(
            IdeaDocument(
                instance_id=idea.instance_id,
                idea_id=idea.id,
                kind="USER_STORIES",
                version=1,
                is_current=True,
                content=content,
            )
        )
    else:
        # Avoid mutating the JSON column in place.
        row.content = content
    db.session.commit()
    return True


def document_markdown(row: Any) -> str:
    content = row.content or {}
    return str(content.get("markdown") or "")
