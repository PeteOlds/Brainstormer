"""Capability-based model routing (REQ.134).

Instead of choosing a model from the idea's lifecycle stage for every run,
secondary actions, chat, diagnosis and release steps resolve a *model role*
(``code``, ``analysis``, ``chat``, ``utility``). An admin configures one
provider/model per role per instance (``model_role_configs``); explicit
per-run overrides and release settings still win.

Precedence per field: explicit per-run override > release config > role
config > stage config (legacy fallback) > prompt config > default. Params use
the same merge. Prompt-scheduled idea generation (``generate_idea``) keeps its
own prompt/SPARK resolution and does not use this resolver.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from flask import current_app

from app.models import (
    PROVIDERS,
    ModelRoleConfig,
    resolve_release,
    resolve_stage,
)

MODEL_ROLES = ("code", "analysis", "chat", "utility")
DEFAULT_PROVIDER = "ollama"
DEFAULT_MODEL = "llama3:8b"
_PARAM_KEYS = ("temperature", "top_p", "num_predict", "num_ctx")

# REQ.134 slice 3: default context/output budgets per role (role config
# num_predict/num_ctx overrides these when set).
ROLE_CONTEXT_CHARS = {"code": 8000, "analysis": 12000, "chat": 8000, "utility": 4000}
ROLE_NUM_PREDICT = {"code": 16000, "analysis": 4000, "chat": 1500, "utility": 800}


def context_chars_for(role: Any) -> int:
    return int(ROLE_CONTEXT_CHARS.get(str(role or "analysis"), 8000))


def num_predict_for(role: Any) -> int:
    return int(ROLE_NUM_PREDICT.get(str(role or "analysis"), 4000))


@dataclass
class ModelRoute:
    """Resolved provider/model/params/skills for one run."""

    provider: str
    model: str
    role: str
    config: Dict[str, Any]
    fallback_model: Optional[str]
    queue: str


def _resolve_opencode_catalog_model(model: str, instance_id: Any) -> str:
    """Resolve a bare OpenCode display name to its real catalogue id (BUG.199).

    The server's display names do not always match their ids (e.g.
    "Hy4.1 flash Free" is "opencode/hy4-flash-free"). Slugifying the display
    name invents a non-existent model id, so check the server catalogue first
    and fall back to the legacy slug heuristic only when it is unavailable.
    """
    from app.models import InstanceAIConfig
    from app.services.opencode_backend import list_server_models

    endpoint = None
    if instance_id is not None:
        cfg = InstanceAIConfig.query.filter_by(
            instance_id=instance_id, provider="opencode"
        ).first()
        endpoint = cfg.endpoint if cfg is not None else None
    if not endpoint:
        try:
            endpoint = current_app.config.get("OPENCODE_SERVER_URL") or None
        except RuntimeError:
            endpoint = None

    slug_fallback = f"opencode/{model.strip().lower().replace(' ', '-')}"
    if not endpoint:
        return slug_fallback
    catalog = list_server_models(endpoint, provider="opencode")
    if not catalog:
        return slug_fallback
    wanted = model.strip().casefold()
    for entry in catalog:
        name = str(entry.get("name") or "")
        eid = str(entry.get("id") or "")
        if wanted in (name.casefold(), eid.casefold()):
            return eid if "/" in eid else f"opencode/{eid}"
    # Catalogue is authoritative: leave an unknown display name bare so
    # opencode_preflight can report the real available models.
    return model.strip()


def role_for_action(action_type: Any) -> str:
    """Model role for a secondary action key (defaults to analysis)."""
    if not action_type:
        return "analysis"
    key = str(getattr(action_type, "value", action_type)).upper()
    if key == "BUILD_CODE":
        return "code"
    try:
        from app.services.secondary_actions import get_action

        entry = get_action(key)
        if entry and entry.get("model_role") in MODEL_ROLES:
            return str(entry["model_role"])
    except Exception:  # pragma: no cover - registry import is cheap/safe
        pass
    return "analysis"


def _default_guidelines() -> list:
    try:
        return list(current_app.config.get("DEFAULT_STAGE_GUIDELINES") or [])
    except RuntimeError:
        return []


def resolve_role(instance_id: Any, role: str) -> Dict[str, Any]:
    """Configured role settings for one instance (only keys the admin set)."""
    if instance_id is None or role not in MODEL_ROLES:
        return {}
    row = ModelRoleConfig.query.filter_by(instance_id=instance_id, role=role).first()
    if row is None:
        return {}
    out: Dict[str, Any] = {}
    if row.provider:
        out["provider"] = row.provider
    if row.model_name:
        out["model_name"] = row.model_name
    if row.fallback_model:
        out["fallback_model"] = row.fallback_model
    for key in _PARAM_KEYS:
        value = getattr(row, key)
        if value is not None:
            out[key] = value
    if row.skills:
        out["skills"] = list(row.skills)
    if row.guidelines:
        defaults = _default_guidelines()
        out["guidelines"] = list(dict.fromkeys([*defaults, *row.guidelines]))
    return out


def queue_for(provider: Any, role: str) -> str:
    """Celery queue for a resolved provider/role pair (REQ.134 slice 2).

    OpenCode keeps its dedicated serial queue; the code role (any other
    provider) gets the provider-agnostic serial ``code`` queue so builds
    do not block chat/analysis/utility on the fast ``ollama`` lane.
    """
    provider_name = str(provider or DEFAULT_PROVIDER).lower()
    if provider_name == "opencode":
        return "opencode"
    if role == "code":
        return "code"
    return "ollama"


def resolve_model(
    idea: Any = None,
    instance_id: Any = None,
    action_type: Any = None,
    role: Optional[str] = None,
    model_override: Optional[str] = None,
    provider_override: Optional[str] = None,
    prompt_config: Any = None,
) -> ModelRoute:
    """Resolve provider, model, merged config and queue for one run."""
    if instance_id is None and idea is not None:
        instance_id = getattr(idea, "instance_id", None)
    if instance_id is None and prompt_config is not None:
        instance_id = getattr(prompt_config, "instance_id", None)
    role_name = role if role in MODEL_ROLES else role_for_action(action_type)

    stage_cfg: Dict[str, Any] = {}
    status_value = None
    if idea is not None:
        status = getattr(idea, "status", None)
        status_value = getattr(status, "value", status)
    if instance_id is not None and status_value:
        stage_cfg = resolve_stage(instance_id, status_value) or {}
    role_cfg = resolve_role(instance_id, role_name)
    release_cfg = (
        {k: v for k, v in (resolve_release(idea) or {}).items() if v is not None}
        if idea is not None
        else {}
    )
    if prompt_config is None and idea is not None:
        # BUG.169: streaming generators can resolve a route after the
        # request session closed. A detached Idea must degrade to the
        # role/stage/default chain instead of raising DetachedInstanceError.
        try:
            prompt_config = getattr(idea, "prompt_config", None)
        except Exception:  # noqa: BLE001 - SQLAlchemy DetachedInstanceError
            prompt_config = None

    merged: Dict[str, Any] = {}
    if prompt_config is not None:
        prompt_provider = getattr(prompt_config, "provider", None)
        if prompt_provider:
            merged["provider"] = prompt_provider
        prompt_model = getattr(prompt_config, "model_name", None)
        if prompt_model:
            merged["model_name"] = prompt_model
    for cfg in (stage_cfg, role_cfg, release_cfg):
        for key, value in cfg.items():
            if value is not None:
                merged[key] = value

    provider = (
        str(provider_override or merged.get("provider") or DEFAULT_PROVIDER)
        .strip()
        .lower()
    )
    if provider not in PROVIDERS:
        provider = DEFAULT_PROVIDER
    model = str(model_override or merged.get("model_name") or DEFAULT_MODEL).strip()
    if provider == "opencode" and model and "/" not in model:
        model = _resolve_opencode_catalog_model(model, instance_id)
    merged["provider"] = provider
    merged["model_name"] = model
    return ModelRoute(
        provider=provider,
        model=model,
        role=role_name,
        config=merged,
        fallback_model=merged.get("fallback_model"),
        queue=queue_for(provider, role_name),
    )
