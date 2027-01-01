"""First-run self-service bootstrap: pull the seeded model roles (REQ.158).

Idempotent, runs in the background on the `default` queue (via beat or an
explicit Retry setup action on the Getting started card), and records its
status in SystemSettings.ai_connections['bootstrap'] so the UI can show
plain-language progress without a developer running `ollama pull`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import structlog

from app.extensions import db
from app.services.ollama_client import OllamaClient
from app.tasks import BaseTask, celery

logger = structlog.get_logger()


def bootstrap_state(settings: Any) -> dict:
    """Return a plain-language bootstrap status dict."""
    data = (settings.ai_connections or {}).get("bootstrap") or {}
    return {
        "state": str(data.get("state") or "pending"),
        "models": list(data.get("models") or []),
        "pulled": list(data.get("pulled") or []),
        "message": str(data.get("message") or ""),
        "updated_at": data.get("updated_at"),
    }


def _save_bootstrap(settings: Any, **updates: Any) -> dict:
    conn = dict(settings.ai_connections or {})
    state = dict(conn.get("bootstrap") or {})
    state.update(updates)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    conn["bootstrap"] = state
    # Never mutate a JSON column in place; always reassign a fresh dict.
    settings.ai_connections = conn
    db.session.commit()
    return state


@celery.task(bind=True, base=BaseTask, name="app.tasks.setup_tasks.bootstrap_models")
def bootstrap_models(self):
    """Pull missing seeded models once; record progress and errors plainly."""
    from flask import current_app

    from app.models import SystemSettings

    if not current_app.config.get("SETUP_AUTO_PULL_MODELS", True):
        return "disabled"
    models = [
        m.strip()
        for m in str(current_app.config.get("SETUP_DEFAULT_MODELS", "")).split(",")
        if m.strip()
    ]
    base_url = str(current_app.config.get("OLLAMA_BASE_URL", "http://localhost:11434"))
    settings = SystemSettings.get_instance()
    _save_bootstrap(
        settings, state="running", models=models, message="Checking installed models…"
    )
    try:
        installed = {
            str(m.get("name") or m.get("model") or "")
            for m in OllamaClient(base_url).list_models_sync()
        }
    except Exception as exc:
        msg = (
            "Local Ollama isn't reachable yet. Start Ollama or choose a hosted "
            "provider, then retry setup."
        )
        _save_bootstrap(settings, state="unavailable", models=models, message=msg)
        logger.warning("setup_ollama_unavailable", error=str(exc)[:200])
        return "unavailable"

    pulled = list(installed.intersection(models))
    for model in models:
        if model in installed:
            continue
        _save_bootstrap(
            settings,
            state="running",
            models=models,
            pulled=pulled,
            message=f"Downloading {model}…",
        )
        try:
            OllamaClient(base_url).pull_model_sync(model)
            pulled.append(model)
        except Exception as exc:
            msg = (
                f"Could not download {model}: {str(exc)[:160]}. "
                "Check disk space and network, then retry setup."
            )
            _save_bootstrap(
                settings, state="error", models=models, pulled=pulled, message=msg
            )
            logger.warning("setup_model_pull_failed", model=model, error=str(exc)[:200])
            return "error"
    _save_bootstrap(
        settings,
        state="ready",
        models=models,
        pulled=pulled,
        message="Ready — your AI models are installed.",
    )
    return "ready"
