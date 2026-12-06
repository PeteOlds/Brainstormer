"""Invite acceptance (public token-based) and admin invite creation helpers."""

from typing import Any

from flask import Blueprint, current_app, request

from app.extensions import db, limiter
from app.models import ASSIGNABLE_ROLES, Instance, InviteToken, Membership, User
from app.services.email import send_email_template
from app.utils import auth
from app.utils.decorators import token_required
from app.utils.responses import api_error, api_ok
from app.utils.tenancy import is_site_admin, user_payload

bp = Blueprint("invites", __name__)


def _client_origin() -> str:
    configured = (current_app.config.get("APP_BASE_URL") or "").strip().rstrip("/")
    if configured:
        return configured
    origin = request.headers.get("Origin")
    if origin:
        return origin.rstrip("/")
    return request.host_url.rstrip("/")


def _invite_link(raw_token: str) -> str:
    return f"{_client_origin()}/accept-invite?token={raw_token}"


def _find_valid_invite(raw_token: str) -> InviteToken | None:
    if not raw_token:
        return None
    row = InviteToken.query.filter_by(
        token_hash=InviteToken.hash_token(raw_token)
    ).first()
    if row is None or not row.is_valid():
        return None
    return row  # type: ignore[no-any-return]


@bp.route("/invites/<raw_token>", methods=["GET"])
@limiter.limit("20 per minute")
def invite_info(raw_token: str) -> Any:
    row = _find_valid_invite(raw_token)
    if row is None:
        return api_error("Invite is invalid or expired.", 404)
    instance = Instance.query.get(row.instance_id)
    user_exists = User.query.filter_by(email=row.email).first() is not None
    return api_ok(
        {
            "email": row.email,
            "role": row.role,
            "instance_name": instance.name if instance else None,
            "instance_id": str(row.instance_id),
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "user_exists": user_exists,
        }
    )


@bp.route("/invites/<raw_token>/accept", methods=["POST"])
@limiter.limit("10 per minute")
def accept_invite(raw_token: str) -> Any:
    row = _find_valid_invite(raw_token)
    if row is None:
        return api_error("Invite is invalid or expired.", 404)

    instance = Instance.query.get(row.instance_id)
    if instance is None:
        return api_error("Invite is invalid or expired.", 404)

    data = request.get_json(silent=True) or {}
    user = User.query.filter_by(email=row.email).first()
    created_user = False
    if user is None:
        password = data.get("password") or ""
        name = (data.get("name") or "").strip()
        if len(password) < 8:
            return api_error("Password must be at least 8 characters.", 400)
        user = User(email=row.email, name=name or None)
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
        created_user = True

    existing = Membership.query.filter_by(
        user_id=user.id, instance_id=row.instance_id
    ).first()
    if existing is None:
        db.session.add(
            Membership(user_id=user.id, instance_id=row.instance_id, role=row.role)
        )
    elif existing.role != row.role:
        # Keep existing role; invite is proof of access to instance.
        pass

    row.mark_used()
    db.session.commit()

    tokens = auth.create_tokens(user.id, user.role.value, user.email, False)
    resp, code = api_ok(
        {
            "user": user_payload(user),
            "access_token": tokens["access_token"],
            "refresh_token": tokens["refresh_token"],
            "created_user": created_user,
            "instance_id": str(row.instance_id),
        },
        "Invite accepted.",
        200,
    )
    # Set cookies so browser flow is signed in immediately.
    from app.routes.auth import _set_auth_cookies

    _set_auth_cookies(resp, tokens, remember=False)
    return resp, code
