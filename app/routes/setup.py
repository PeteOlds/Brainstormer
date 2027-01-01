"""First-run Getting started status and retry (REQ.158)."""

from __future__ import annotations

from flask import Blueprint

from app.utils.decorators import token_required
from app.utils.responses import api_accepted, api_ok

setup_bp = Blueprint("setup", __name__)


@setup_bp.route("/setup/status", methods=["GET"])
@token_required
def setup_status(user):
    """Plain-language setup status for the Getting started card."""
    from app.models import SystemSettings
    from app.tasks.setup_tasks import bootstrap_state

    settings = SystemSettings.get_instance()
    state = bootstrap_state(settings)
    build_roots = (settings.builds or {}).get("roots") or []
    return api_ok(
        {
            "bootstrap": state,
            "ready": state["state"] == "ready"
            and len(state["pulled"]) >= len(state["models"]),
            "build_roots_configured": bool(build_roots),
            "message": state["message"],
        }
    )


@setup_bp.route("/setup/retry", methods=["POST"])
@token_required
def setup_retry(user):
    """Queue an idempotent setup retry (no shell commands needed)."""
    from app.tasks.setup_tasks import bootstrap_models

    bootstrap_models.apply_async(queue="default")
    return api_accepted({"queued": True})
