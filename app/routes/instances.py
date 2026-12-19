import json
import os
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, current_app, request

from app.extensions import db
from app.models import Instance, Membership
from app.services.internal_prompts import get_internal_prompt
from app.utils.decorators import admin_required, site_admin_required, token_required
from app.utils.responses import api_error, api_ok
from app.utils.tenancy import current_instance_id, is_site_admin

bp = Blueprint("instances", __name__)
from app.services.instance_helpers import (  # noqa: F401
    _instance_admin,
    _last_admin_guard,
    _managed_live,
    _managed_row,
    _member_entry,
    _optional_float,
    _require_instance_admin,
    _runbook_entry_exists,
    _spec_from_build_version,
)


@bp.route("/instances", methods=["GET"])
@token_required
def list_instances(user):
    """Own instances (memberships); site admins see everything."""
    if is_site_admin(user):
        instances = Instance.query.order_by(Instance.number.asc()).all()
        return api_ok(
            {"instances": [i.to_dict(include_billing=True) for i in instances]}
        )
    memberships = Membership.query.filter_by(user_id=user.id).all()
    ids = [m.instance_id for m in memberships if m.instance_id is not None]
    instances = (
        Instance.query.filter(Instance.id.in_(ids))
        .order_by(Instance.number.asc())
        .all()
        if ids
        else []
    )
    payload = []
    for inst in instances:
        role = Membership.get_role(user.id, inst.id)
        payload.append(
            inst.to_dict(include_billing=role in ("INSTANCE_ADMIN", "SITE_ADMIN"))
        )
    return api_ok({"instances": payload})


@bp.route("/instances", methods=["POST"])
@site_admin_required
def create_instance_route(user):
    """Create an instance (number, name); config copies from Instance 1."""
    from app.services import instances as instance_svc

    data = request.get_json(silent=True) or {}
    raw_number = data.get("number")
    if raw_number is None or isinstance(raw_number, bool):
        return api_error("number is required and must be an integer.", 400)
    try:
        number = int(raw_number)
    except (TypeError, ValueError):
        return api_error("number is required and must be an integer.", 400)
    name = (data.get("name") or "").strip()
    if not name:
        return api_error("name is required.", 400)
    if len(name) > 200:
        return api_error("name must be 200 characters or fewer.", 400)

    try:
        instance = instance_svc.create_instance(number, name)
    except instance_svc.InstanceError as exc:
        return api_error(str(exc), 409)
    return api_ok({"instance": instance.to_dict()}, "Instance created.", 201)


@bp.route("/instances/<uuid:instance_id>", methods=["PATCH"])
@site_admin_required
def update_instance(user, instance_id):
    """Update paid/free details for one instance (site admin only)."""
    instance = Instance.query.get(instance_id)
    if instance is None:
        return api_error("Not found.", 404)

    data = request.get_json(silent=True) or {}
    updates = {}

    if "is_free" in data:
        if not isinstance(data["is_free"], bool):
            return api_error("is_free must be a boolean.", status_code=400)
        updates["is_free"] = data["is_free"]

    if "renewal_date" in data:
        raw = data["renewal_date"]
        if raw is None or raw == "":
            updates["renewal_date"] = None
        elif isinstance(raw, str):
            try:
                parsed = date.fromisoformat(raw)
            except ValueError:
                return api_error(
                    "renewal_date must be an ISO date (YYYY-MM-DD).", status_code=400
                )
            if parsed < date.today():
                return api_error(
                    "renewal_date must be a future date or blank.", status_code=400
                )
            updates["renewal_date"] = parsed
        else:
            return api_error(
                "renewal_date must be an ISO date or null.", status_code=400
            )

    if "comment" in data:
        raw = data["comment"]
        if raw is not None and not isinstance(raw, str):
            return api_error("comment must be a string or null.", status_code=400)
        updates["comment"] = (raw or "").strip() or None

    if "payment_reference" in data:
        raw = data["payment_reference"]
        if raw is not None and not isinstance(raw, str):
            return api_error(
                "payment_reference must be a string or null.", status_code=400
            )
        if raw and len(raw.strip()) > 200:
            return api_error(
                "payment_reference must be 200 characters or fewer.", status_code=400
            )
        updates["payment_reference"] = raw.strip() if raw and raw.strip() else None

    if "amount_paid" in data:
        raw = data["amount_paid"]
        if raw is None or raw == "":
            updates["amount_paid"] = None
        else:
            try:
                amount = Decimal(str(raw))
            except (InvalidOperation, ValueError):
                return api_error(
                    "amount_paid must be a number or null.", status_code=400
                )
            if amount < 0:
                return api_error(
                    "amount_paid must be zero or greater.", status_code=400
                )
            updates["amount_paid"] = amount.quantize(Decimal("0.01"))

    if "currency" in data:
        raw = data["currency"]
        if raw is None or raw == "":
            updates["currency"] = "NZD"
        elif isinstance(raw, str) and len(raw.strip()) == 3 and raw.strip().isalpha():
            updates["currency"] = raw.strip().upper()
        else:
            return api_error("currency must be a 3-letter ISO code.", status_code=400)

    if "paid_by" in data:
        raw = data["paid_by"]
        if raw is not None and not isinstance(raw, str):
            return api_error("paid_by must be a string or null.", status_code=400)
        if raw and len(raw.strip()) > 200:
            return api_error(
                "paid_by must be 200 characters or fewer.", status_code=400
            )
        updates["paid_by"] = raw.strip() if raw and raw.strip() else None

    for flag in ("promotional", "charitable"):
        if flag in data:
            if not isinstance(data[flag], bool):
                return api_error(f"{flag} must be a boolean.", status_code=400)
            updates[flag] = data[flag]

    # Free→Paid transition auto-sets renewal_date to +12 months if not supplied.
    became_paid = updates.get("is_free") is False and instance.is_free
    if became_paid and "renewal_date" not in updates:
        updates["renewal_date"] = date.today().replace(year=date.today().year + 1)

    for key, value in updates.items():
        setattr(instance, key, value)
    db.session.commit()
    return api_ok({"instance": instance.to_dict(include_billing=True)})


@bp.route("/instances/<uuid:instance_id>", methods=["GET"])
@token_required
def get_instance(user, instance_id):
    """One instance: members of it, or site admins. Else 404 (no leaking)."""
    instance = Instance.query.get(instance_id)
    if instance is None:
        return api_error("Not found.", 404)
    if not is_site_admin(user):
        role = Membership.get_role(user.id, instance.id)
        if role is None:
            return api_error("Not found.", 404)
        if current_instance_id() is not None and current_instance_id() != instance.id:
            return api_error("Not found.", 404)
        return api_ok(
            {
                "instance": instance.to_dict(
                    include_billing=role in ("INSTANCE_ADMIN", "SITE_ADMIN")
                )
            }
        )
    return api_ok({"instance": instance.to_dict(include_billing=True)})


@bp.route("/instances/<uuid:instance_id>/ai-configs", methods=["GET"])
@token_required
def list_ai_configs(user, instance_id):
    """Provider configs for one instance (keys never leave the server)."""
    from app.models import InstanceAIConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    configs = InstanceAIConfig.query.filter_by(instance_id=instance.id).all()
    return api_ok({"configs": [c.to_dict() for c in configs]})


@bp.route("/instances/<uuid:instance_id>/ai-configs", methods=["PUT"])
@token_required
def upsert_ai_config(user, instance_id):
    """Create or update one provider config. `key` is write-only."""
    from app.models import (
        CUTOFF_BEHAVIOURS,
        OPENCODE_WORKSPACES,
        PROVIDERS,
        InstanceAIConfig,
    )

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    provider = (data.get("provider") or "").strip().lower()
    if provider not in PROVIDERS:
        return api_error(
            f"provider is required and must be one of {', '.join(PROVIDERS)}.",
            status_code=400,
        )
    config = InstanceAIConfig.query.filter_by(
        instance_id=instance.id, provider=provider
    ).first()
    if config is None:
        config = InstanceAIConfig(instance_id=instance.id, provider=provider)
        db.session.add(config)

    if "key" in data:
        key = data["key"]
        if key is not None and not isinstance(key, str):
            return api_error("key must be a string or null.", status_code=400)
        if key:
            config.api_key = key
        elif key is None:
            config._api_key = None
    if "endpoint" in data:
        endpoint = data["endpoint"]
        if endpoint is not None and (
            not isinstance(endpoint, str) or len(endpoint) > 255
        ):
            return api_error(
                "endpoint must be a string up to 255 chars or null.", status_code=400
            )
        if endpoint:
            from app.utils.net import UnsafeEndpoint, validate_llm_endpoint

            try:
                validate_llm_endpoint(
                    endpoint,
                    allow_hosts={current_app.config.get("OLLAMA_BASE_URL", "")},
                )
            except UnsafeEndpoint as exc:
                return api_error(f"endpoint is not allowed: {exc}", status_code=400)
        config.endpoint = endpoint or None
    if "model_allowlist" in data:
        allowlist = data["model_allowlist"]
        if not isinstance(allowlist, list) or any(
            not isinstance(m, str) for m in allowlist
        ):
            return api_error(
                "model_allowlist must be a list of strings.", status_code=400
            )
        config.model_allowlist = list(allowlist)
    if "embedding_model" in data:
        embedding_model = data["embedding_model"]
        if embedding_model is not None and not isinstance(embedding_model, str):
            return api_error(
                "embedding_model must be a string or null.", status_code=400
            )
        config.embedding_model = embedding_model or None
    if "budget_cents" in data:
        budget = data["budget_cents"]
        if budget is not None and (
            isinstance(budget, bool) or not isinstance(budget, int) or budget < 0
        ):
            return api_error(
                "budget_cents must be a non-negative integer or null.", status_code=400
            )
        config.budget_cents = budget
    if "cutoff_behaviour" in data:
        if data["cutoff_behaviour"] not in CUTOFF_BEHAVIOURS:
            return api_error(
                f"cutoff_behaviour must be one of {', '.join(CUTOFF_BEHAVIOURS)}.",
                status_code=400,
            )
        config.cutoff_behaviour = data["cutoff_behaviour"]
    if "degrade_model" in data:
        degrade_model = data["degrade_model"]
        if degrade_model is not None and (
            not isinstance(degrade_model, str) or len(degrade_model) > 100
        ):
            return api_error(
                "degrade_model must be a string up to 100 chars or null.",
                status_code=400,
            )
        config.degrade_model = degrade_model or None
    if "chat_enabled" in data:
        if not isinstance(data["chat_enabled"], bool):
            return api_error("chat_enabled must be a boolean.", status_code=400)
        config.chat_enabled = data["chat_enabled"]
    if "opencode_workspace" in data:
        # Repo mode grants filesystem access, so only a Site Admin may
        # change it. Re-stating the current value is a no-op anyone may do
        # (otherwise instance admins could never save an opencode config,
        # since edit forms always submit the field).
        if data["opencode_workspace"] not in OPENCODE_WORKSPACES:
            return api_error(
                f"opencode_workspace must be one of {', '.join(OPENCODE_WORKSPACES)}.",
                status_code=400,
            )
        if data["opencode_workspace"] != (
            config.opencode_workspace or "sandbox"
        ) and not is_site_admin(user):
            return api_error(
                "opencode_workspace can only be changed by a Site Admin.",
                status_code=403,
            )
        config.opencode_workspace = data["opencode_workspace"]
    if "use_proxy" in data:
        if not isinstance(data["use_proxy"], bool):
            return api_error("use_proxy must be a boolean.", status_code=400)
        if data["use_proxy"] and not config.virtual_key:
            return api_error(
                "Provision a proxy key first (provision-proxy-key CLI).",
                status_code=400,
            )
        config.use_proxy = data["use_proxy"]
    db.session.commit()
    return api_ok({"config": config.to_dict()})


@bp.route("/instances/<uuid:instance_id>/ai-configs/test", methods=["POST"])
@admin_required
def test_ai_config(user, instance_id):
    """Run a tiny prompt against a provider config to verify connectivity."""
    from app.models import InstanceAIConfig
    from app.services.llm_backends import _litellm_generate, get_provider_config
    from app.services.ollama_client import OllamaClient
    from app.utils.tenancy import current_instance_id

    data = request.get_json() or {}
    provider = (data.get("provider") or "").strip().lower()
    if not provider:
        return api_error("provider is required.", status_code=400)

    # Allow testing unsaved values by overriding from the request body.
    override_key = data.get("key")
    override_endpoint = data.get("endpoint")
    override_model = data.get("model")

    if provider == "ollama":
        base_url = override_endpoint or current_app.config.get("OLLAMA_BASE_URL")
        model = override_model or "llama3:8b"
        client = OllamaClient(base_url, timeout=15.0)
        try:
            resp = client.generate_sync(
                model=model,
                prompt="Reply with OK.",
                system=None,
                format=None,
                options={"num_predict": 8},
                keep_alive=None,
            )
            text = (resp.get("response") or "").strip()
            return api_ok({"ok": True, "reply": text[:200]})
        except Exception as exc:  # noqa: BLE001
            return api_ok({"ok": False, "error": str(exc)})
        finally:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass

    if provider == "opencode":
        from app.services.opencode_backend import list_server_models

        cfg = get_provider_config(instance_id, provider)
        server_url = override_endpoint or (
            (cfg.endpoint if cfg else None)
            or current_app.config.get("OPENCODE_SERVER_URL")
            or ""
        )
        try:
            models = list_server_models(server_url, provider=provider)
            return api_ok({"ok": True, "models": models[:5]})
        except Exception as exc:  # noqa: BLE001
            return api_ok({"ok": False, "error": str(exc)})

    # Hosted providers
    config = get_provider_config(instance_id, provider)
    api_key = override_key or (config.api_key if config else None)
    endpoint = override_endpoint or (config.endpoint if config else None)
    model = override_model or (
        (config.model_allowlist[0] if (config and config.model_allowlist) else None)
        or (
            "gpt-4o-mini"
            if provider == "openai"
            else (
                "claude-3-5-haiku-latest"
                if provider == "anthropic"
                else "gemini-1.5-flash"
            )
        )
    )
    if not api_key:
        return api_ok({"ok": False, "error": "No API key configured."})
    try:
        result = _litellm_generate(
            model=model,
            prompt="Reply with OK.",
            system=None,
            options={"num_predict": 8},
            api_key=api_key,
            endpoint=endpoint,
            timeout=20.0,
            json_mode=False,
        )
        return api_ok({"ok": True, "reply": (result.text or "").strip()[:200]})
    except Exception as exc:  # noqa: BLE001
        return api_ok({"ok": False, "error": str(exc)})


@bp.route("/instances/<uuid:instance_id>/guides", methods=["POST"])
@token_required
def upload_guide(user, instance_id):
    """Upload a markdown guide (paid instances only)."""
    import os

    from app.models import Instance

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    if instance.is_free:
        return api_error(
            "Guide uploads are only available for paid instances.", status_code=403
        )
    if "file" not in request.files:
        return api_error("file field required", 400)
    f = request.files["file"]
    if not f or not f.filename:
        return api_error("empty file", 400)
    if not f.filename.lower().endswith(".md"):
        return api_error("only markdown (.md) files allowed", 400)
    # 10 MB limit
    f.seek(0, 2)
    size = f.tell()
    f.seek(0)
    if size > 10 * 1024 * 1024:
        return api_error("file too large (max 10 MB)", 400)

    from app.services.discovery import instance_guidelines_dir

    upload_dir = instance_guidelines_dir(instance.id)
    os.makedirs(upload_dir, exist_ok=True)
    from werkzeug.utils import secure_filename

    name = secure_filename(f.filename)
    if not name:
        return api_error("invalid filename", 400)
    path = upload_dir / name
    f.save(str(path))
    return api_ok({"name": path.stem, "file": path.name, "size": size})


@bp.route("/instances/<uuid:instance_id>/branding", methods=["GET", "POST"])
@token_required
def instance_branding(user, instance_id):
    """Paid instances may upload a logo, icon and stylesheet."""
    import os

    from werkzeug.utils import secure_filename

    from app.models import InstanceBranding

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    row = InstanceBranding.query.filter_by(instance_id=instance.id).first()
    if request.method == "GET":
        return api_ok({"branding": row.to_dict() if row else {}})
    if instance.is_free:
        return api_error("Branding is only available for paid instances.", 403)

    limits = {
        "logo": (2 * 1024 * 1024, {".png", ".jpg", ".jpeg", ".webp"}),
        "icon": (2 * 1024 * 1024, {".ico", ".png"}),
        "stylesheet": (1024 * 1024, {".css"}),
    }
    if not any(field in request.files for field in limits):
        return api_error("logo, icon or stylesheet file required.", 400)
    if row is None:
        row = InstanceBranding(instance_id=instance.id)
        db.session.add(row)
    upload_dir = os.path.join(
        current_app.root_path, "static", "instances", str(instance.id)
    )
    os.makedirs(upload_dir, exist_ok=True)
    for field, (max_size, extensions) in limits.items():
        uploaded = request.files.get(field)
        if uploaded is None or not uploaded.filename:
            continue
        ext = os.path.splitext(uploaded.filename.lower())[1]
        if ext not in extensions:
            return api_error(f"{field} has an unsupported file type.", 400)
        uploaded.seek(0, 2)
        size = uploaded.tell()
        uploaded.seek(0)
        if size > max_size:
            return api_error(f"{field} is too large.", 400)
        name = f"{field}_{secure_filename(uploaded.filename)}"
        uploaded.save(os.path.join(upload_dir, name))
        setattr(
            row,
            f"{field}_url",
            f"/static/instances/{instance.id}/{name}",
        )
    db.session.commit()
    return api_ok({"branding": row.to_dict()})


@bp.route("/instances/<uuid:instance_id>/design-guide", methods=["GET", "POST"])
@token_required
def instance_design_guide(user, instance_id):
    """Paid instances may upload a markdown design guide for generation."""
    from app.models import InstanceBranding
    from app.services.discovery import instance_guidelines_dir

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    guide = instance_guidelines_dir(instance.id) / "DESIGN_GUIDE.md"
    if request.method == "GET":
        if not guide.exists():
            return api_ok({"body": ""})
        return api_ok({"body": guide.read_text(encoding="utf-8")})
    if instance.is_free:
        return api_error("Design guides are only available for paid instances.", 403)
    f = request.files.get("file")
    if f is None or not (f.filename or "").lower().endswith(".md"):
        return api_error("only markdown (.md) files allowed", 400)
    f.seek(0, 2)
    size = f.tell()
    f.seek(0)
    if size > 10 * 1024 * 1024:
        return api_error("file too large (max 10 MB)", 400)
    guide.parent.mkdir(parents=True, exist_ok=True)
    f.save(str(guide))
    row = InstanceBranding.query.filter_by(instance_id=instance.id).first()
    if row is None:
        row = InstanceBranding(instance_id=instance.id)
        db.session.add(row)
    row.design_guide_url = f"/api/v1/instances/{instance.id}/design-guide"
    db.session.commit()
    return api_ok({"design_guide_url": row.design_guide_url})


@bp.route("/instances/<uuid:instance_id>/guides/<name>", methods=["DELETE"])
@token_required
def delete_guide(user, instance_id, name):
    """Delete an uploaded guide."""
    import os

    from app.models import Instance

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    if instance.is_free:
        return api_error(
            "Guide uploads are only available for paid instances.", status_code=403
        )
    from app.services.discovery import instance_guidelines_dir

    upload_dir = instance_guidelines_dir(instance.id)
    path = (upload_dir / f"{name}.md").resolve()
    if upload_dir.resolve() not in path.parents:
        return api_error("invalid name", 400)
    if path.exists():
        path.unlink()
    return api_ok({"deleted": name})


@bp.route("/instances/<uuid:instance_id>/spend", methods=["GET"])
@token_required
def instance_spend(user, instance_id):
    """Spend and token usage for an instance over a rolling window.

    Query params:
        days (int, default 30, clamp 1..365) — rolling window for usage totals.
        provider (str, optional) — restrict to one provider.
        model (str, optional) — restrict to one model on that provider.

    Returns totals plus a per-provider breakdown (with a per-model map)
    and a per-model list, so the Spend tab can chart usage per provider
    and per model. Budget status stays on the 30-day instance window.
    """
    from sqlalchemy import func

    from app.models import AISpendLedger, InstanceAIConfig
    from app.services.llm_backends import (
        SPEND_WINDOW_DAYS,
        instance_spend_cents,
        spend_breakdown,
    )

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    days = request.args.get("days", type=int, default=SPEND_WINDOW_DAYS)
    days = max(1, min(int(days), 365))
    provider = (request.args.get("provider") or "").strip() or None
    model = (request.args.get("model") or "").strip() or None
    if provider and not provider:
        provider = None
    if model and provider:
        # Resolve a concrete provider/model pair cheaply for callers.
        pass
    breakdown = spend_breakdown(instance.id, days=days, provider=provider, model=model)
    by_provider = breakdown["by_provider"]
    budgets = {}
    for config in InstanceAIConfig.query.filter_by(instance_id=instance.id).all():
        spent = instance_spend_cents(instance.id) if config.budget_cents else None
        budgets[config.provider] = {
            "budget_cents": config.budget_cents,
            "spent_cents": spent,
            "exhausted": spent is not None and spent >= config.budget_cents,
        }
    return api_ok(
        {
            "instance_id": str(instance.id),
            "window_days": days,
            "prompt_tokens": breakdown["prompt_tokens"],
            "completion_tokens": breakdown["completion_tokens"],
            "cost_cents": breakdown["cost_cents"],
            "by_provider": by_provider,
            "by_model": breakdown["by_model"],
            "budgets": budgets,
        }
    )


@bp.route("/instances/<uuid:instance_id>/ideas/<uuid:idea_id>/usage", methods=["GET"])
@token_required
def instance_idea_usage(user, instance_id, idea_id):
    """Token usage and cost per provider/model for a single idea.

    Covers the idea's own runs (generation and secondary actions); full
    pipeline child steps already point at the parent idea via idea_id, so
    they roll into the same breakdown.
    """
    from app.models import AISpendLedger, Idea, PromptRun
    from app.services.llm_backends import usage_breakdown

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    idea = Idea.query.filter_by(id=idea_id, instance_id=instance.id).first()
    if idea is None:
        return api_error("idea not found", status_code=404)
    run_ids = [
        row.id
        for row in PromptRun.query.filter_by(instance_id=instance.id, idea_id=idea.id)
        .order_by(PromptRun.created_at.desc())
        .all()
    ]
    rows = []
    if run_ids:
        rows = AISpendLedger.query.filter(
            AISpendLedger.instance_id == instance.id,
            AISpendLedger.run_id.in_(run_ids),
        ).all()
    grouped = usage_breakdown(rows)
    return api_ok(
        {
            "instance_id": str(instance.id),
            "idea_id": str(idea.id),
            "prompt_tokens": grouped["prompt_tokens"],
            "completion_tokens": grouped["completion_tokens"],
            "cost_cents": grouped["cost_cents"],
            "by_provider": grouped["by_provider"],
            "by_model": grouped["by_model"],
        }
    )


@bp.route(
    "/instances/<uuid:instance_id>/releases/<uuid:release_id>/usage", methods=["GET"]
)
@token_required
def instance_release_usage(user, instance_id, release_id):
    """Token usage and cost for a release (its child ideas' runs).

    A release is a batch of child ideas; usage is summed across those
    children plus the parent run that spawned the batch, when present.
    """
    from app.models import AISpendLedger, Idea, PromptRun, Release
    from app.services.llm_backends import usage_breakdown

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    release = Release.query.filter_by(id=release_id, instance_id=instance.id).first()
    if release is None:
        return api_error("release not found", status_code=404)
    idea_ids = [
        row.id
        for row in Idea.query.filter_by(
            release_id=release.id, instance_id=instance.id
        ).all()
    ]
    run_ids = []
    if idea_ids:
        run_ids = [
            row.id
            for row in PromptRun.query.filter(
                PromptRun.instance_id == instance.id, PromptRun.idea_id.in_(idea_ids)
            ).all()
        ]
    rows = []
    if run_ids:
        rows = AISpendLedger.query.filter(
            AISpendLedger.instance_id == instance.id,
            AISpendLedger.run_id.in_(run_ids),
        ).all()
    grouped = usage_breakdown(rows)
    return api_ok(
        {
            "instance_id": str(instance.id),
            "release_id": str(release.id),
            "prompt_tokens": grouped["prompt_tokens"],
            "completion_tokens": grouped["completion_tokens"],
            "cost_cents": grouped["cost_cents"],
            "by_provider": grouped["by_provider"],
            "by_model": grouped["by_model"],
        }
    )


@bp.route("/instances/<uuid:instance_id>/build-targets", methods=["GET"])
@token_required
def list_build_targets(user, instance_id):
    """Named repos BUILD_CODE runs may write into (this instance)."""
    from app.models import InstanceBuildTarget

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    targets = (
        InstanceBuildTarget.query.filter_by(instance_id=instance.id)
        .order_by(InstanceBuildTarget.name)
        .all()
    )
    from app.services.build_service import build_roots

    roots = build_roots()
    from app.models import SystemSettings

    settings = SystemSettings.get_instance()
    configured = ((settings.builds or {}).get("default_root") or "").strip() or None
    return api_ok(
        {
            "targets": [t.to_dict() for t in targets],
            "defaults": {
                "projects_root": roots[0] if roots else None,
                "configured_root": configured,
            },
        }
    )


@bp.route("/instances/<uuid:instance_id>/build-targets", methods=["POST"])
@token_required
def create_build_target(user, instance_id):
    """Register a repo for BUILD_CODE runs. Path must resolve under
    OPENCODE_BUILD_ROOTS and be an existing directory (fail closed)."""
    from app.models import InstanceBuildTarget
    from app.services.build_service import BuildError, ensure_target_path

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name or len(name) > 100:
        return api_error("name is required (up to 100 chars).", status_code=400)
    if InstanceBuildTarget.query.filter_by(instance_id=instance.id, name=name).first():
        return api_error(
            f"A build target named '{name}' already exists.", status_code=409
        )
    try:
        path = ensure_target_path(data.get("path"))
    except BuildError as exc:
        return api_error(str(exc), status_code=400)
    target = InstanceBuildTarget(
        instance_id=instance.id,
        name=name,
        path=path,
        created_by_id=user.id,
    )
    db.session.add(target)
    db.session.commit()
    return api_ok({"target": target.to_dict()}, status_code=201)


@bp.route(
    "/instances/<uuid:instance_id>/build-targets/<uuid:target_id>",
    methods=["DELETE"],
)
@token_required
def delete_build_target(user, instance_id, target_id):
    """Remove a build target (pending previews for it can no longer write)."""
    from app.models import InstanceBuildTarget

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    target = InstanceBuildTarget.query.filter_by(
        id=target_id, instance_id=instance.id
    ).first()
    if target is None:
        return api_error("Unknown build target for this instance.", status_code=404)
    db.session.delete(target)
    db.session.commit()
    return api_ok({"deleted": str(target_id)})


@bp.route("/instances/<uuid:instance_id>/managed-apps", methods=["GET"])
@token_required
def list_managed_apps(user, instance_id):
    """Supervised apps with live status (stale running rows reconcile)."""
    from app.models import ManagedApp

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    rows = (
        ManagedApp.query.filter_by(instance_id=instance.id)
        .order_by(ManagedApp.updated_at.desc())
        .all()
    )
    return api_ok({"apps": [_managed_live(r) for r in rows]})


@bp.route("/instances/<uuid:instance_id>/managed-apps", methods=["POST"])
@token_required
def upsert_managed_app(user, instance_id):
    """Point supervision at a confirmed build (creates or reconfigures).
    Body: {idea_id, target_id}. Only written versions can run."""
    import uuid as uuid_mod

    from app.models import Idea, InstanceBuildTarget, ManagedApp, SecondaryActionResult

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        idea_id = uuid_mod.UUID(str(data.get("idea_id")))
        target_id = uuid_mod.UUID(str(data.get("target_id")))
    except (ValueError, TypeError, AttributeError):
        return api_error("idea_id and target_id are required.", status_code=400)
    idea = Idea.query.filter_by(id=idea_id, instance_id=instance.id).first()
    if idea is None:
        return api_error("Unknown idea for this instance.", status_code=404)
    target = InstanceBuildTarget.query.filter_by(
        id=target_id, instance_id=instance.id
    ).first()
    if target is None:
        return api_error("Unknown build target for this instance.", status_code=404)
    versions = (
        SecondaryActionResult.query.filter_by(idea_id=idea.id, action_type="BUILD_CODE")
        .order_by(SecondaryActionResult.version.desc())
        .all()
    )
    version_row = next(
        (
            r
            for r in versions
            if (r.result_data or {}).get("written")
            and str(r.target_id or "") == str(target.id)
        ),
        None,
    )
    if version_row is None:
        return api_error(
            "Nothing runnable here yet — confirm a build for this repo first.",
            status_code=400,
        )
    spec, display, spec_err = _spec_from_build_version(
        version_row, target, idea.reference_code
    )
    if spec_err:
        return api_error(spec_err, status_code=400)
    out = version_row.result_data or {}
    try:
        port = int(out.get("port")) if out.get("port") else None
    except (TypeError, ValueError):
        port = None
    row = ManagedApp.query.filter_by(idea_id=idea.id, target_id=target.id).first()
    created = row is None
    if created:
        row = ManagedApp(
            instance_id=instance.id,
            idea_id=idea.id,
            target_id=target.id,
            state="stopped",
        )
        db.session.add(row)
    row.target_name = target.name
    row.build_version = version_row.version
    row.port = port
    row.workdir = spec["workdir"]
    row.command = display
    row.health_url = spec["health_url"]
    row.open_url = spec.get("open_url") or spec["health_url"]
    row.log_path = spec["log_path"]
    row.spec = spec
    db.session.commit()
    return api_ok(
        {"app": _managed_live(row), "reconfigured": not created},
        status_code=201 if created else 200,
    )


@bp.route(
    "/instances/<uuid:instance_id>/managed-apps/<uuid:app_id>/start",
    methods=["POST"],
)
@token_required
def start_managed_app_route(user, instance_id, app_id):
    """Enqueue the (slow) bring-up: venv setup, install, launch, record."""
    from celery import chain

    from app.models import ManagedApp
    from app.tasks.supervision_tasks import start_managed_app, verify_build

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    row = _managed_row(instance.id, app_id)
    if row is None:
        return api_error("Unknown supervised app for this instance.", status_code=404)
    if not (row.spec or {}).get("run_argv"):
        return api_error(
            "The recorded start command cannot be run safely — "
            "reconfigure from a current build first.",
            status_code=400,
        )
    # Double presses must not launch twins. Two signals, either wins:
    # an answering health endpoint (cross-container truth), or a live
    # pid in this namespace (same-process truth, e.g. tests). A starting
    # row older than 30 minutes is an orphaned task (see:
    # unregistered-task loss) — allow a retry.
    from app.services.runner import get_runner, poll_health

    if poll_health(row.health_url) is True:
        row.state = "running"
        row.last_error = None
        db.session.commit()
        return api_ok({"app": _managed_live(row), "already": True})
    live = get_runner().status(row.pid, None)
    if live["state"] == "running" and live["pid"] == row.pid:
        row.state = "running"
        row.last_error = None
        db.session.commit()
        return api_ok({"app": _managed_live(row), "already": True})
    if row.state == "starting" and row.updated_at is not None:
        from app.models.types import ensure_aware

        age = datetime.now(timezone.utc) - ensure_aware(row.updated_at)
        if age.total_seconds() < 30 * 60:
            return api_ok({"app": _managed_live(row), "already": True})
    row.state = "starting"
    row.last_error = None
    from app.models import PromptRun, PromptRunStatus

    run = PromptRun(
        instance_id=instance.id,
        action_type="APP_START",
        triggered_by="manual",
        idea_id=row.idea_id,
        status=PromptRunStatus.PENDING,
        job_type="app",
        queue="default",
    )
    db.session.add(run)
    db.session.commit()
    chain(
        start_managed_app.s(str(row.id), str(run.id)).set(
            queue="default", soft_time_limit=1500, time_limit=1620
        ),
        verify_build.si(str(row.idea_id), str(row.target_id)).set(queue="default"),
    ).apply_async()
    return api_ok({"app": _managed_live(row)}, status_code=202)


@bp.route(
    "/instances/<uuid:instance_id>/managed-apps/<uuid:app_id>/stop",
    methods=["POST"],
)
@token_required
def stop_managed_app_route(user, instance_id, app_id):
    """Enqueue the stop on a worker: pids are container-local, so only a
    worker sharing the spawner's PID namespace may signal the process
    group (a direct kill from the web container could hit an unrelated
    process reusing the same pid)."""
    from app.models import ManagedApp
    from app.tasks.supervision_tasks import stop_managed_app

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    row = _managed_row(instance.id, app_id)
    if row is None:
        return api_error("Unknown supervised app for this instance.", status_code=404)
    row.state = "stopping"
    from app.models import PromptRun, PromptRunStatus

    run = PromptRun(
        instance_id=instance.id,
        action_type="APP_STOP",
        triggered_by="manual",
        idea_id=row.idea_id,
        status=PromptRunStatus.PENDING,
        job_type="app",
        queue="default",
    )
    db.session.add(run)
    db.session.commit()
    stop_managed_app.apply_async(
        args=[str(row.id), str(run.id)],
        queue="default",
        soft_time_limit=120,
        time_limit=180,
    )
    return api_ok({"app": _managed_live(row)}, status_code=202)


@bp.route(
    "/instances/<uuid:instance_id>/managed-apps/<uuid:app_id>/diagnose",
    methods=["POST"],
)
@token_required
def diagnose_managed_app(user, instance_id, app_id):
    """Ask the local LLM to diagnose a failed supervised app from its log."""
    from app.models import ManagedApp

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    row = _managed_row(instance.id, app_id)
    if row is None:
        return api_error("Unknown supervised app for this instance.", status_code=404)

    log_path = _managed_log_path(row)
    log_text = ""
    if log_path and os.path.exists(log_path):
        try:
            with open(log_path, "r", errors="replace") as fh:
                lines = fh.readlines()
            # BUG.106: one line is not enough context — the model echoed
            # a raw fragment (`name '_re' is not defined`) as the answer.
            log_text = "".join(lines[-30:])[-3000:]
        except OSError:
            log_text = ""

    last_error_line = ""
    for line in reversed(log_text.splitlines()):
        if line.strip():
            last_error_line = line.strip()
            break
    prompt = get_internal_prompt("diagnose_app").render(
        LAST_ERROR=last_error_line[:200],
        LOG_TAIL=log_text or "n/a",
    )
    try:
        from app.services.model_routing import resolve_model

        _route = resolve_model(instance_id=instance.id, role="utility")
        provider = _route.provider
        model = _route.model
    except Exception:
        provider = "ollama"
        model = "llama3:8b"

    class _Prompt:
        pass

    p = _Prompt()
    p.provider = provider
    p.model_name = model
    p.instance_id = instance.id

    try:
        from app.services.llm_backends import generate_for_prompt

        # BUG.112: 20s starved cold local models; match chat's 120s.
        result = generate_for_prompt(p, prompt, json_mode=False, timeout=120.0)
        diagnosis = result.text
    except Exception:
        # Fall back to local Ollama with one retry and a friendly JSON
        # result, using the stage's resolved model (not the hardcoded
        # default, which may not even be installed).
        try:
            from app.services.diagnosis import diagnose_with_ollama

            diagnosis = diagnose_with_ollama(prompt, model=model, timeout=120.0)
        except Exception as exc2:
            return api_ok({"diagnosis": f"Diagnosis failed: {exc2}"})
    # Never hand back a bare echoed log fragment as the diagnosis.
    diagnosis = (diagnosis or "").strip()
    if diagnosis.startswith("Unknown:"):
        diagnosis = diagnosis[len("Unknown:") :].strip()
    if not diagnosis or diagnosis == last_error_line:
        diagnosis = (
            "The app failed to start. "
            f"The last log line was: {last_error_line[:200] or 'see the app log'}. "
            "Open the app log for the full traceback, fix the reported "
            "issue, then press Start again."
        )
    # BUG.170: never hand the user a vague "contact the developers" answer.
    from app.services.diagnosis import actionable_fallback, is_actionable_diagnosis

    if not is_actionable_diagnosis(diagnosis):
        diagnosis = actionable_fallback(last_error=last_error_line)
    return api_ok({"diagnosis": diagnosis})


def _managed_log_path(row):
    """Log path for a managed app, tolerating legacy JSON-string specs."""
    spec = row.spec if isinstance(row.spec, dict) else {}
    if isinstance(row.spec, str):
        try:
            parsed = json.loads(row.spec)
            spec = parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            spec = {}
    path = spec.get("log_path") or row.log_path
    return path if isinstance(path, str) else ""


@bp.route(
    "/instances/<uuid:instance_id>/managed-apps/<uuid:app_id>/logs",
    methods=["GET"],
)
@token_required
def managed_app_logs(user, instance_id, app_id):
    """Tail the app's stdout/stderr log (newest last, capped)."""
    from app.models import ManagedApp
    from app.services.runner import get_runner

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    row = _managed_row(instance.id, app_id)
    if row is None:
        return api_error("Unknown supervised app for this instance.", status_code=404)
    try:
        lines = max(1, min(int(request.args.get("lines", 200)), 500))
    except (TypeError, ValueError):
        lines = 200
    return api_ok(
        {"lines": get_runner().tail(_managed_log_path(row), lines), "state": row.state}
    )


@bp.route(
    "/instances/<uuid:instance_id>/managed-apps/<uuid:app_id>/logs/clear",
    methods=["POST"],
)
@token_required
def clear_managed_app_logs(user, instance_id, app_id):
    """Truncate a supervised app's log in place (admin only)."""
    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    row = _managed_row(instance.id, app_id)
    if row is None:
        return api_error("Unknown supervised app for this instance.", status_code=404)
    path = _managed_log_path(row)
    if not path or not os.path.exists(path):
        return api_ok({"cleared": False, "message": "No log file to clear."})
    try:
        with open(path, "w", encoding="utf-8"):
            pass
    except OSError as exc:
        return api_error(f"Could not clear logs: {exc}", status_code=500)
    return api_ok({"cleared": True})


@bp.route("/instances/<uuid:instance_id>/oauth", methods=["GET"])
@token_required
def list_oauth_configs(user, instance_id):
    """Social login credentials per provider (secrets never leave)."""
    from app.models import TenantOAuthConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    configs = TenantOAuthConfig.query.filter_by(instance_id=instance.id).all()
    return api_ok({"configs": [c.to_dict() for c in configs]})


@bp.route("/instances/<uuid:instance_id>/oauth", methods=["PUT"])
@token_required
def upsert_oauth_config(user, instance_id):
    """Create or update one provider's OAuth credentials (secret write-only).

    Apple note: paste a generated client-secret JWT (Apple has no static
    secret); rotation happens at Apple, then update here.
    """
    from app.models import OAUTH_PROVIDERS, TenantOAuthConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    provider = (data.get("provider") or "").strip().lower()
    if provider not in OAUTH_PROVIDERS:
        return api_error(
            f"provider is required and must be one of {', '.join(OAUTH_PROVIDERS)}.",
            status_code=400,
        )
    client_id = (data.get("client_id") or "").strip()
    if not client_id or len(client_id) > 255:
        return api_error("client_id is required (max 255 chars).", status_code=400)
    secret = data.get("client_secret")
    if secret is not None and not isinstance(secret, str):
        return api_error("client_secret must be a string or null.", status_code=400)
    config = TenantOAuthConfig.query.filter_by(
        instance_id=instance.id, provider_name=provider
    ).first()
    if config is None:
        config = TenantOAuthConfig(instance_id=instance.id, provider_name=provider)
        db.session.add(config)
    config.client_id = client_id
    if secret:
        config.client_secret = secret
    elif secret is None:
        config._client_secret = None
    db.session.commit()
    return api_ok({"config": config.to_dict()})


@bp.route("/instances/<uuid:instance_id>/members", methods=["GET"])
@token_required
def list_members(user, instance_id):
    """Membership roster for one instance."""
    from app.models import Membership as MembershipModel

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    memberships = MembershipModel.query.filter_by(instance_id=instance.id).all()
    return api_ok({"members": [_member_entry(m) for m in memberships]})


@bp.route("/instances/<uuid:instance_id>/invites", methods=["POST"])
@token_required
def create_invite(user, instance_id):
    """Create and email an instance invite (single-use token)."""
    from app.models import ASSIGNABLE_ROLES
    from app.models import InviteToken as InviteTokenModel
    from app.models import Membership as MembershipModel
    from app.models import User as UserModel
    from app.services.email import send_email_template

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    role = data.get("role", "USER")
    if not email or "@" not in email:
        return api_error("A valid email is required.", 400)
    if role not in ASSIGNABLE_ROLES:
        return api_error(f"role must be one of {ASSIGNABLE_ROLES}.", 400)

    target = UserModel.query.filter_by(email=email).first()
    if target is not None:
        existing = MembershipModel.query.filter_by(
            user_id=target.id, instance_id=instance.id
        ).first()
        if existing is not None:
            return api_error("User is already a member of this instance.", 409)

    # Invalidate previous unused invites for the same email+instance.
    stale = InviteTokenModel.query.filter_by(
        instance_id=instance.id, email=email, used_at=None
    ).all()
    for row in stale:
        row.used_at = datetime.now(timezone.utc)

    raw, invite = InviteTokenModel.create(
        instance_id=instance.id,
        email=email,
        role=role,
        invited_by=user.id,
        hours=72,
    )
    db.session.commit()

    origin = (current_app.config.get("APP_BASE_URL") or "").strip().rstrip("/")
    if not origin:
        origin = request.headers.get("Origin", request.host_url.rstrip("/")).rstrip("/")
    link = f"{origin}/accept-invite?token={raw}"
    send_email_template(
        "invite",
        to=email,
        instance_name=instance.name,
        link=link,
        expires_hours="72",
    )
    return api_ok(
        {
            "invite": invite.to_dict(),
            "email_sent": True,
        },
        "Invite sent.",
        201,
    )


@bp.route("/instances/<uuid:instance_id>/members", methods=["POST"])
@token_required
def add_member(user, instance_id):
    """Add an existing user to an instance (by email)."""
    from app.models import (
        ASSIGNABLE_ROLES,
    )
    from app.models import Membership as MembershipModel
    from app.models import User as UserModel

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    if not email:
        return api_error("email is required.", 400)
    target = UserModel.query.filter_by(email=email).first()
    if target is None:
        return api_error("No user with that email.", 404)
    role = data.get("role", "USER")
    if role not in ASSIGNABLE_ROLES:
        return api_error(f"role must be one of {ASSIGNABLE_ROLES}.", 400)
    existing = MembershipModel.query.filter_by(
        user_id=target.id, instance_id=instance.id
    ).first()
    if existing is not None:
        return api_error("User is already a member of this instance.", 409)
    m = MembershipModel(user_id=target.id, instance_id=instance.id, role=role)
    db.session.add(m)
    db.session.commit()
    return api_ok({"member": _member_entry(m)}, "Added.", 201)


@bp.route("/instances/<uuid:instance_id>/members/<uuid:member_id>", methods=["PATCH"])
@token_required
def update_member(user, instance_id, member_id):
    """Change a member's role (any assignable role; SITE_ADMIN is global-only)."""
    from app.models import (
        ASSIGNABLE_ROLES,
        ROLE_INSTANCE_ADMIN,
        ROLE_USER,
    )
    from app.models import Membership as MembershipModel
    from app.models import User as UserModel

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    if data.get("role") not in ASSIGNABLE_ROLES:
        return api_error(
            f"role must be one of {', '.join(ASSIGNABLE_ROLES)}.", status_code=400
        )
    membership = MembershipModel.query.filter_by(
        user_id=member_id, instance_id=instance.id
    ).first()
    if membership is None:
        return api_error("Member not found.", 404)
    if str(member_id) == str(user.id) and not is_site_admin(user):
        return api_error("You cannot change your own membership.", 403)
    target = UserModel.query.get(member_id)
    if target is None:
        return api_error("User not found.", 404)
    if "name" in data and data["name"] is not None:
        target.name = str(data["name"]).strip()
    if "email" in data and data["email"]:
        new_email = str(data["email"]).strip().lower()
        existing = UserModel.query.filter(
            UserModel.email == new_email, UserModel.id != target.id
        ).first()
        if existing is not None:
            return api_error("Email already in use.", 400)
        target.email = new_email
    if "avatar_url" in data:
        target.avatar_url = data["avatar_url"]
    if "role" in data:
        if data["role"] not in ASSIGNABLE_ROLES:
            return api_error(
                f"role must be one of {', '.join(ASSIGNABLE_ROLES)}.",
                status_code=400,
            )
        if membership.role == ROLE_INSTANCE_ADMIN and data["role"] == ROLE_USER:
            blocked = _last_admin_guard(instance.id, member_id)
            if blocked:
                return blocked
        membership.role = data["role"]
    db.session.commit()
    return api_ok({"member": _member_entry(membership)})


@bp.route("/instances/<uuid:instance_id>/members/<uuid:member_id>", methods=["DELETE"])
@token_required
def remove_member(user, instance_id, member_id):
    """Remove a membership (never yourself, never the last admin)."""
    from app.models import ROLE_INSTANCE_ADMIN
    from app.models import Membership as MembershipModel

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    membership = MembershipModel.query.filter_by(
        user_id=member_id, instance_id=instance.id
    ).first()
    if membership is None:
        return api_error("Member not found.", 404)
    if str(member_id) == str(user.id):
        return api_error("You cannot remove your own membership.", 403)
    if membership.role == ROLE_INSTANCE_ADMIN:
        blocked = _last_admin_guard(instance.id, member_id)
        if blocked:
            return blocked
    db.session.delete(membership)
    db.session.commit()
    return api_ok({"removed": str(member_id)})


@bp.route(
    "/instances/<uuid:instance_id>/members/<uuid:member_id>/reset-password",
    methods=["POST"],
)
@token_required
def reset_member_password(user, instance_id, member_id):
    """Reset a member's password (admin only). Returns the temp password once."""
    from app.models import User as UserModel

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    membership = None
    from app.models import Membership as MembershipModel

    membership = MembershipModel.query.filter_by(
        user_id=member_id, instance_id=instance.id
    ).first()
    if membership is None:
        return api_error("Member not found.", 404)
    target = UserModel.query.get(member_id)
    if target is None:
        return api_error("User not found.", 404)
    import secrets
    import string

    alphabet = string.ascii_letters + string.digits
    temp = "".join(secrets.choice(alphabet) for _ in range(12))
    target.set_password(temp)
    db.session.commit()
    return api_ok({"user_id": str(member_id), "temp_password": temp})


@bp.route("/instances/<uuid:instance_id>/export", methods=["GET"])
@token_required
def export_instance_bundle(user, instance_id):
    """Download this instance's JSON bundle (self-service export)."""
    from flask import jsonify

    from app.services import backup as backup_svc

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    try:
        bundle = backup_svc.export_instance(instance.id)
    except backup_svc.BackupIntegrityError as exc:
        return api_error(str(exc), 404)
    response = jsonify(bundle)
    response.headers["Content-Disposition"] = (
        f"attachment; filename=instance-{instance.number}.json"
    )
    return response


@bp.route("/instances/<uuid:instance_id>/entitlements", methods=["GET"])
@token_required
def list_entitlements(user, instance_id):
    """Granted keys (resolved) plus stored overrides and billing flags."""
    from app.models import InstanceEntitlement, resolve_entitlements

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    rows = InstanceEntitlement.query.filter_by(instance_id=instance.id).all()
    return api_ok(
        {
            "instance_id": str(instance.id),
            "is_free": instance.is_free,
            "status": instance.status,
            "granted": sorted(resolve_entitlements(instance)),
            "overrides": [r.to_dict() for r in rows],
        }
    )


@bp.route("/instances/<uuid:instance_id>/entitlements", methods=["PUT"])
@site_admin_required
def set_entitlement(user, instance_id):
    """Grant/revoke one entitlement (site admin; billing is manual)."""
    from app.models import ENTITLEMENTS, InstanceEntitlement

    instance = Instance.query.get(instance_id)
    if instance is None:
        return api_error("Not found.", 404)
    data = request.get_json(silent=True) or {}
    key = (data.get("key") or "").strip()
    if key not in ENTITLEMENTS:
        return api_error(
            f"key must be one of {', '.join(ENTITLEMENTS)}.", status_code=400
        )
    granted = data.get("granted", True)
    if not isinstance(granted, bool):
        return api_error("granted must be a boolean.", status_code=400)
    limits = data.get("limits", {})
    if not isinstance(limits, dict):
        return api_error("limits must be an object.", status_code=400)
    row = InstanceEntitlement.query.filter_by(instance_id=instance.id, key=key).first()
    if row is None:
        row = InstanceEntitlement(instance_id=instance.id, key=key)
        db.session.add(row)
    row.granted = granted
    row.limits = dict(limits)
    db.session.commit()
    return api_ok({"entitlement": row.to_dict()})


@bp.route("/instances/<uuid:instance_id>/github-config", methods=["GET"])
@token_required
def get_github_config(user, instance_id):
    """Per-instance GitHub push settings (PAT never returned)."""
    from app.models import InstanceGitHubConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    row = InstanceGitHubConfig.query.filter_by(instance_id=instance.id).first()
    return api_ok({"github_config": row.to_dict() if row else None})


@bp.route("/instances/<uuid:instance_id>/github-config", methods=["PUT"])
@token_required
def upsert_github_config(user, instance_id):
    """Create or update the instance's GitHub repo + PAT (admin)."""
    import re

    from app.models import InstanceGitHubConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    row = InstanceGitHubConfig.query.filter_by(instance_id=instance.id).first()
    if row is None:
        row = InstanceGitHubConfig(instance_id=instance.id, repo="", branch="main")
        db.session.add(row)
    if "repo" in data:
        repo = (data.get("repo") or "").strip()
        if repo and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            return api_error("repo must look like 'owner/name'.", status_code=400)
        if repo:
            row.repo = repo
    if "branch" in data:
        branch = (data.get("branch") or "").strip() or "main"
        if len(branch) > 100:
            return api_error("branch must be 100 characters or fewer.", status_code=400)
        row.branch = branch
    if "pat" in data:
        pat = data.get("pat")
        if pat is None or (isinstance(pat, str) and not pat.strip()):
            row.pat = None
        elif isinstance(pat, str):
            row.pat = pat.strip()
        else:
            return api_error("pat must be text.", status_code=400)
    if not row.repo:
        db.session.rollback()
        return api_error("repo is required (e.g. 'my-org/my-app').", status_code=400)
    db.session.commit()
    return api_ok({"github_config": row.to_dict()})


@bp.route("/instances/<uuid:instance_id>/github-config", methods=["DELETE"])
@token_required
def delete_github_config(user, instance_id):
    """Remove the instance's GitHub settings (pushes stop working)."""
    from app.models import InstanceGitHubConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    InstanceGitHubConfig.query.filter_by(instance_id=instance.id).delete()
    db.session.commit()
    return api_ok({"cleared": str(instance.id)})


@bp.route("/instances/<uuid:instance_id>/stage-config", methods=["GET"])
@token_required
def list_stage_configs(user, instance_id):
    """Per-stage AI settings for one instance (stages without rows inherit)."""
    from app.models import STAGES, StageAIConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    rows = StageAIConfig.query.filter_by(instance_id=instance.id).all()
    by_stage = {r.stage: r.to_dict() for r in rows}
    return api_ok(
        {
            # Return an entry for every stage: configured ones carry their
            # settings, unconfigured ones carry just the stage name so the
            # frontend can render an "inherits" card with an edit button.
            "stages": [by_stage.get(stage) or {"stage": stage} for stage in STAGES],
        }
    )


@bp.route("/instances/<uuid:instance_id>/stage-config/autonomous", methods=["PUT"])
@token_required
def apply_autonomous_defaults(user, instance_id):
    """Add the autonomous guideline to every stage, keeping other settings."""
    from flask import current_app

    from app.models import STAGES, StageAIConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    name = str(
        (current_app.config.get("DEFAULT_STAGE_GUIDELINES") or ["Guide_Autonomous"])[0]
    )
    touched = []
    for stage in STAGES:
        row = StageAIConfig.query.filter_by(
            instance_id=instance.id, stage=stage
        ).first()
        if row is None:
            row = StageAIConfig(instance_id=instance.id, stage=stage, guidelines=[name])
            db.session.add(row)
        elif name not in (row.guidelines or []):
            row.guidelines = [*(row.guidelines or []), name]
        touched.append(row.to_dict())
    db.session.commit()
    return api_ok({"stages": touched})


@bp.route("/instances/<uuid:instance_id>/stage-config", methods=["PUT"])
@token_required
def upsert_stage_config(user, instance_id):
    """Create or update one stage's AI settings (unchecked keys inherit)."""
    from app.models import PROVIDERS, STAGES, StageAIConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    stage = (data.get("stage") or "").strip().upper()
    if stage not in STAGES:
        return api_error(
            f"stage is required and must be one of {', '.join(STAGES)}.",
            status_code=400,
        )
    provider = data.get("provider")
    if provider is not None:
        provider = str(provider).strip().lower() or None
        if provider is not None and provider not in PROVIDERS:
            return api_error(
                f"provider must be one of {', '.join(PROVIDERS)}.",
                status_code=400,
            )
    temperature = _optional_float(data.get("temperature"), "temperature", 0, 2)
    if isinstance(temperature, tuple):
        return temperature
    top_p = _optional_float(data.get("top_p"), "top_p", 0, 1)
    if isinstance(top_p, tuple):
        return top_p
    num_predict = data.get("num_predict")
    if num_predict is not None:
        try:
            num_predict = int(num_predict)
        except (TypeError, ValueError):
            return api_error("num_predict must be an integer.", status_code=400)
        if not 1 <= num_predict <= 4096:
            return api_error("num_predict must be 1-4096.", status_code=400)
    num_ctx = data.get("num_ctx")
    if num_ctx is not None:
        try:
            num_ctx = int(num_ctx)
        except (TypeError, ValueError):
            return api_error("num_ctx must be an integer.", status_code=400)
        if not 512 <= num_ctx <= 131072:
            return api_error("num_ctx must be 512-131072.", status_code=400)
    for list_key in ("skills", "guidelines"):
        if list_key in data and (
            not isinstance(data[list_key], list)
            or any(not isinstance(v, str) for v in data[list_key])
        ):
            return api_error(f"{list_key} must be a list of strings.", status_code=400)
    model_name = data.get("model_name")
    if model_name is not None:
        model_name = str(model_name).strip() or None
        if model_name is not None and len(model_name) > 100:
            return api_error(
                "model_name must be 100 characters or fewer.", status_code=400
            )
    row = StageAIConfig.query.filter_by(instance_id=instance.id, stage=stage).first()
    if row is None:
        row = StageAIConfig(instance_id=instance.id, stage=stage)
        db.session.add(row)
    if "provider" in data:
        row.provider = provider
    if "model_name" in data:
        row.model_name = model_name
        # OpenCode models are addressed as "provider/model" (e.g.
        # "opencode/beam-free"). Storing a bare display name ("Beam Free")
        # makes the CLI reject the run with "Invalid model reference".
        if (
            model_name is not None
            and (data.get("provider") or row.provider) == "opencode"
            and "/" not in model_name
        ):
            return api_error(
                "OpenCode model_name must be 'provider/model' (e.g. 'opencode/beam-free').",
                status_code=400,
            )
    if "temperature" in data:
        row.temperature = temperature
    if "top_p" in data:
        row.top_p = top_p
    if "num_predict" in data:
        row.num_predict = num_predict
    if "num_ctx" in data:
        row.num_ctx = num_ctx
    if "skills" in data:
        row.skills = list(data["skills"])
    if "guidelines" in data:
        row.guidelines = list(data["guidelines"])
    db.session.commit()
    return api_ok({"stage_config": row.to_dict()})


@bp.route("/instances/<uuid:instance_id>/model-roles", methods=["GET"])
@token_required
def list_model_roles(user, instance_id):
    """Per-role AI model settings for one instance (REQ.134)."""
    from app.models import MODEL_ROLES, ModelRoleConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    rows = ModelRoleConfig.query.filter_by(instance_id=instance.id).all()
    by_role = {row.role: row.to_dict() for row in rows}
    return api_ok(
        {"roles": [by_role.get(role) or {"role": role} for role in MODEL_ROLES]}
    )


@bp.route("/instances/<uuid:instance_id>/model-roles", methods=["PUT"])
@token_required
def upsert_model_role(user, instance_id):
    """Create or update one model role (REQ.134).

    Provider may be any configured provider value (ollama, opencode,
    openai, anthropic, gemini); unset fields inherit from the next layer.
    """
    from app.models import MODEL_ROLES, PROVIDERS, ModelRoleConfig

    instance, err = _require_instance_admin(user, instance_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    role = (data.get("role") or "").strip().lower()
    if role not in MODEL_ROLES:
        return api_error(
            f"role is required and must be one of {', '.join(MODEL_ROLES)}.",
            status_code=400,
        )
    provider = data.get("provider")
    if provider is not None:
        provider = str(provider).strip().lower() or None
        if provider is not None and provider not in PROVIDERS:
            return api_error(
                f"provider must be one of {', '.join(PROVIDERS)}.",
                status_code=400,
            )
    temperature = _optional_float(data.get("temperature"), "temperature", 0, 2)
    if isinstance(temperature, tuple):
        return temperature
    top_p = _optional_float(data.get("top_p"), "top_p", 0, 1)
    if isinstance(top_p, tuple):
        return top_p
    num_predict = data.get("num_predict")
    if num_predict is not None:
        try:
            num_predict = int(num_predict)
        except (TypeError, ValueError):
            return api_error("num_predict must be an integer.", status_code=400)
        if not 1 <= num_predict <= 4096:
            return api_error("num_predict must be 1-4096.", status_code=400)
    num_ctx = data.get("num_ctx")
    if num_ctx is not None:
        try:
            num_ctx = int(num_ctx)
        except (TypeError, ValueError):
            return api_error("num_ctx must be an integer.", status_code=400)
        if not 512 <= num_ctx <= 131072:
            return api_error("num_ctx must be 512-131072.", status_code=400)
    for list_key in ("skills", "guidelines"):
        if list_key in data and (
            not isinstance(data[list_key], list)
            or any(not isinstance(v, str) for v in data[list_key])
        ):
            return api_error(f"{list_key} must be a list of strings.", status_code=400)
    model_name = data.get("model_name")
    if model_name is not None:
        model_name = str(model_name).strip() or None
        if model_name is not None and len(model_name) > 100:
            return api_error(
                "model_name must be 100 characters or fewer.", status_code=400
            )
    fallback_model = data.get("fallback_model")
    if fallback_model is not None:
        fallback_model = str(fallback_model).strip() or None
        if fallback_model is not None and len(fallback_model) > 100:
            return api_error(
                "fallback_model must be 100 characters or fewer.", status_code=400
            )
    row = ModelRoleConfig.query.filter_by(instance_id=instance.id, role=role).first()
    if row is None:
        row = ModelRoleConfig(instance_id=instance.id, role=role)
        db.session.add(row)
    if "provider" in data:
        row.provider = provider
    effective_provider = (row.provider or "").lower()
    if "model_name" in data:
        if (
            model_name is not None
            and effective_provider == "opencode"
            and "/" not in model_name
        ):
            return api_error(
                "OpenCode model_name must be 'provider/model' "
                "(e.g. 'opencode/beam-free').",
                status_code=400,
            )
        row.model_name = model_name
    if "fallback_model" in data:
        row.fallback_model = fallback_model
    if "temperature" in data:
        row.temperature = temperature
    if "top_p" in data:
        row.top_p = top_p
    if "num_predict" in data:
        row.num_predict = num_predict
    if "num_ctx" in data:
        row.num_ctx = num_ctx
    if "skills" in data:
        row.skills = list(data["skills"])
    if "guidelines" in data:
        row.guidelines = list(data["guidelines"])
    db.session.commit()
    return api_ok({"model_role": row.to_dict()})
