"""Plain-language error messages for secondary action runs (BUG.191).

`PromptRun.error` stores raw exception text for debugging. This module turns
that text into something a non-technical user can act on, while preserving
specific, already-readable reasons (like model preflight suggestions).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.models import PromptRun, PromptRunStatus
from app.models.types import ensure_aware

_NOISE_PREFIXES = (
    "ProviderError: ",
    "billiard.exceptions.SoftTimeLimitExceeded: ",
    "celery.exceptions.SoftTimeLimitExceeded: ",
    "SoftTimeLimitExceeded: ",
    "SoftTimeLimitExceeded()",
    "ApiException(",
)


def friendly_action_error(raw: str | None) -> str:
    """Return a plain-language, single-paragraph reason for a failed run."""
    text = (raw or "").strip()
    if not text:
        return "This step stopped unexpectedly. Try running it again."
    low = text.lower()

    if "softtimelimitexceeded" in low or "soft time limit" in low:
        return (
            "This step took too long and was stopped. Try again, or choose a "
            "faster model in the run dialog."
        )
    if "orphaned: no live job" in low:
        return "The background task was interrupted. Try running this step again."
    if "not available on the opencode server" in low or "model unavailable" in low:
        # Preflight already gives a plain list of valid models.
        line = text.splitlines()[0].strip()
        for prefix in _NOISE_PREFIXES:
            if line.startswith(prefix):
                line = line[len(prefix) :].strip()
        return line
    if "connection refused" in low or "_connecterror" in low or "read timed out" in low:
        return (
            "Could not reach the AI model. Check that the model is running, "
            "then try again."
        )
    if "provider not configured" in low or "not configured for this instance" in low:
        return "This AI provider is not set up yet. Ask your administrator to configure it."

    # Drop tracebacks and take the first meaningful exception line.
    for prefix in _NOISE_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :].strip()
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.startswith(("Traceback", "  File ", "    "))
    ]
    message = lines[0] if lines else text
    if message.startswith("ApiException(") and message.endswith(")"):
        inner = message[len("ApiException(") : -1]
        # ApiException(status): message -> keep the human part.
        if "): " in inner:
            message = inner.split("): ", 1)[1].strip()
        else:
            message = inner.strip()
    if len(message) > 400:
        message = message[:397].rstrip() + "…"
    return message or "This step stopped unexpectedly. Try running it again."


def _aware(value: Any) -> datetime | None:
    """Normalise naive SQLite datetimes to aware UTC for comparisons."""
    if value is None:
        return None
    dt = ensure_aware(value)
    return dt if isinstance(dt, datetime) else datetime.min.replace(tzinfo=timezone.utc)


def action_failures_for_idea(idea: Any) -> list[dict[str, Any]]:
    """Unresolved friendly failures per action type for an idea (BUG.191).

    A failed run is suppressed when a *later successful run* of the same
    action type resolved it. Each remaining failure also reports whether a
    current artefact exists, so the UI can distinguish "no working build"
    from "a later rebuild was interrupted but your current build is fine"
    (IDEA-5799).
    """
    from app.models import SecondaryActionResult

    runs = (
        PromptRun.query.filter(
            PromptRun.idea_id == idea.id,
            PromptRun.status.in_([PromptRunStatus.FAILED, PromptRunStatus.SUCCESS]),
            PromptRun.action_type.isnot(None),
        )
        .order_by(PromptRun.finished_at.desc(), PromptRun.created_at.desc())
        .all()
    )
    current = {
        (
            row.action_type.value
            if hasattr(row.action_type, "value")
            else str(row.action_type)
        ): row
        for row in SecondaryActionResult.query.filter_by(
            idea_id=idea.id, is_current=True
        ).all()
    }
    last_success: dict[str, Any] = {}
    for run in runs:
        key = str(run.action_type)
        stamp = _aware(run.finished_at) or _aware(run.created_at)
        if run.status == PromptRunStatus.SUCCESS and stamp is not None:
            if key not in last_success or stamp > last_success[key]:
                last_success[key] = stamp

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for run in runs:
        if run.status != PromptRunStatus.FAILED:
            continue
        key = str(run.action_type)
        if key in seen:
            continue
        stamp = _aware(run.finished_at) or _aware(run.created_at)
        success_at = last_success.get(key)
        if success_at is not None and (stamp is None or stamp <= success_at):
            continue
        seen.add(key)
        row = current.get(key)
        verification = (
            (row.result_data or {}).get("verification") if row is not None else None
        )
        out.append(
            {
                "action_type": key,
                "error": friendly_action_error(run.error),
                "provider": run.provider,
                "model": run.model,
                "finished_at": (
                    run.finished_at.isoformat() if run.finished_at else None
                ),
                "has_current_result": row is not None,
                "current_version": int(row.version) if row is not None else None,
                "current_verified": (
                    isinstance(verification, dict)
                    and verification.get("state") == "healthy"
                ),
            }
        )
    return out
