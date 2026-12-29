"""Deterministic staleness of pipeline artefacts after idea content edits (REQ.138).

Staleness is derived from the `IdeaEdit` audit trail rather than a stored flag:
an artefact is stale when a content-affecting edit happened after it was
produced. Non-content edits (such as comment flags) never mark an artefact
stale, and stale artefacts remain fully usable.
"""

from datetime import datetime, timedelta

from app.models import IdeaEdit
from app.models.types import ensure_aware

PIPELINE_ACTION_TYPES = frozenset({"PRD_DOC", "DESIGN_DOC", "BUILD_CODE"})
DOWNSTREAM_ACTION_TYPES = frozenset({"DESIGN_DOC", "BUILD_CODE"})
CONTENT_FIELD_SUFFIXES = frozenset(
    {"raw_content", "prompt_title", "structured_content"}
)
# Same-second edit/run ties should not mark a just-finished artefact stale.
TIMESTAMP_TOLERANCE = timedelta(seconds=1)


def is_content_edit_field(field):
    """Return True for `IdeaEdit.field` values that change idea content."""
    if not field:
        return False
    if "structured_content." in field:
        return True
    return field.rsplit(".", 1)[-1] in CONTENT_FIELD_SUFFIXES


def latest_content_edit(idea_id):
    """Return the newest content-affecting `IdeaEdit` for an idea, or None."""
    rows = (
        IdeaEdit.query.filter_by(idea_id=idea_id)
        .order_by(IdeaEdit.edited_at.desc())
        .all()
    )
    for row in rows:
        if is_content_edit_field(row.field):
            return row
    return None


def _parse_timestamp(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return ensure_aware(value)
    try:
        return ensure_aware(datetime.fromisoformat(value))
    except (TypeError, ValueError):
        return None


def annotate_action_staleness(actions, content_edited_at):
    """Add `stale` / `stale_reason` to pipeline action result dicts in place.

    `content_edited_at` is an aware datetime (or None) from the latest
    content-affecting `IdeaEdit`. A current Brief that is stale also makes any
    current Design/Build derived from that Brief stale.
    """
    cutoff = ensure_aware(content_edited_at) if content_edited_at else None
    stale_prd_at = None
    if cutoff is not None:
        for action in actions:
            if action.get("action_type") != "PRD_DOC" or not action.get(
                "is_current", True
            ):
                continue
            executed_at = _parse_timestamp(action.get("executed_at"))
            if executed_at is not None and executed_at + TIMESTAMP_TOLERANCE < cutoff:
                stale_prd_at = (
                    executed_at
                    if stale_prd_at is None
                    else max(stale_prd_at, executed_at)
                )

    for action in actions:
        if action.get("action_type") not in PIPELINE_ACTION_TYPES:
            continue
        executed_at = _parse_timestamp(action.get("executed_at"))
        stale = (
            cutoff is not None
            and executed_at is not None
            and executed_at + TIMESTAMP_TOLERANCE < cutoff
        )
        reason = (
            "Idea content was edited after this result was produced." if stale else None
        )
        if (
            not stale
            and stale_prd_at is not None
            and action.get("action_type") in DOWNSTREAM_ACTION_TYPES
            and action.get("is_current", True)
            and executed_at is not None
            and executed_at <= stale_prd_at
        ):
            stale = True
            reason = "The Brief this result was based on is stale."
        action["stale"] = stale
        action["stale_reason"] = reason
    return actions
