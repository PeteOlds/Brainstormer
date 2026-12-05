"""Notification inbox, subscription, and bookmark APIs."""

from typing import Any

from flask import Blueprint, request

from app.extensions import db
from app.models import (
    EVENT_TYPES,
    Bookmark,
    Idea,
    Notification,
    NotificationSubscription,
)
from app.utils.decorators import token_required
from app.utils.responses import api_error, api_ok
from app.utils.tenancy import current_instance_id

bp = Blueprint("notifications", __name__)


@bp.route("/notifications", methods=["GET"])
@token_required
def list_notifications(user):
    from sqlalchemy import desc

    instance_id = current_instance_id()
    query = Notification.query.filter_by(recipient_id=user.id)
    if instance_id is not None:
        query = query.filter_by(instance_id=instance_id)
    unread = query.filter(Notification.read_at.is_(None)).count()
    rows = query.order_by(desc(Notification.created_at)).limit(100).all()
    return api_ok(
        {
            "notifications": [row.to_dict() for row in rows],
            "unread_count": unread,
        }
    )


@bp.route("/notifications/<uuid:notification_id>/read", methods=["POST"])
@token_required
def mark_read(user, notification_id):
    from datetime import datetime, timezone

    row = Notification.query.filter_by(id=notification_id, recipient_id=user.id).first()
    if row is None:
        return api_error("Notification not found.", status_code=404)
    if row.read_at is None:
        row.read_at = datetime.now(timezone.utc)
        db.session.commit()
    return api_ok({"notification": row.to_dict()})


@bp.route("/notifications/read-all", methods=["POST"])
@token_required
def mark_all_read(user):
    from datetime import datetime, timezone

    instance_id = current_instance_id()
    query = Notification.query.filter_by(recipient_id=user.id, read_at=None)
    if instance_id is not None:
        query = query.filter_by(instance_id=instance_id)
    now = datetime.now(timezone.utc)
    for row in query.all():
        row.read_at = now
    db.session.commit()
    return api_ok({"updated": True})


@bp.route("/notifications/subscriptions", methods=["GET"])
@token_required
def subscriptions(user):
    instance_id = current_instance_id()
    rows = NotificationSubscription.query.filter_by(
        user_id=user.id, instance_id=instance_id
    ).all()
    by_type = {row.event_type: bool(row.enabled) for row in rows}
    return api_ok(
        {
            "subscriptions": [
                {"event_type": kind, "enabled": by_type.get(kind, True)}
                for kind in EVENT_TYPES
            ]
        }
    )


@bp.route("/notifications/subscriptions/<event_type>", methods=["PUT"])
@token_required
def set_subscription(user, event_type):
    if event_type not in EVENT_TYPES:
        return api_error("Unknown event type.", status_code=404)
    instance_id = current_instance_id()
    if instance_id is None:
        return api_error("Pick an instance first.", status_code=400)
    body = request.get_json(silent=True) or {}
    enabled = bool(body.get("enabled", True))
    row = NotificationSubscription.query.filter_by(
        user_id=user.id, instance_id=instance_id, event_type=event_type
    ).first()
    if row is None:
        row = NotificationSubscription(
            user_id=user.id, instance_id=instance_id, event_type=event_type
        )
        db.session.add(row)
    row.enabled = enabled
    db.session.commit()
    return api_ok({"event_type": event_type, "enabled": enabled})


def _set_all_subscriptions(user_id: Any, instance_id: Any, *, enabled: bool) -> None:
    """Enable/disable all event subscriptions for a user in an instance."""
    rows = NotificationSubscription.query.filter_by(
        user_id=user_id, instance_id=instance_id
    ).all()
    by_type = {row.event_type: row for row in rows}
    for event_type in EVENT_TYPES:
        row = by_type.get(event_type)
        if row is None:
            row = NotificationSubscription(
                user_id=user_id, instance_id=instance_id, event_type=event_type
            )
            db.session.add(row)
        row.enabled = enabled


@bp.route("/bookmarks", methods=["GET"])
@token_required
def list_bookmarks(user: Any) -> Any:
    instance_id = current_instance_id()
    query = Bookmark.query.filter_by(user_id=user.id)
    if instance_id is not None:
        query = query.filter_by(instance_id=instance_id)
    rows = query.order_by(Bookmark.created_at.desc()).all()
    idea_ids = [row.idea_id for row in rows]
    ideas = (
        {str(i.id): i for i in Idea.query.filter(Idea.id.in_(idea_ids)).all()}
        if idea_ids
        else {}
    )
    items = []
    for row in rows:
        idea = ideas.get(str(row.idea_id))
        items.append(
            {
                **row.to_dict(),
                "reference_code": idea.reference_code if idea else None,
                "prompt_title": idea.prompt_title if idea else None,
                "status": (
                    idea.status.value
                    if idea and hasattr(idea.status, "value")
                    else (str(idea.status) if idea else None)
                ),
            }
        )
    return api_ok({"bookmarks": items})


@bp.route("/bookmarks", methods=["POST"])
@token_required
def create_bookmark(user: Any) -> Any:
    instance_id = current_instance_id()
    if instance_id is None:
        return api_error("Pick an instance first.", status_code=400)
    body = request.get_json(silent=True) or {}
    idea_id = body.get("idea_id")
    if not idea_id:
        return api_error("idea_id is required.", status_code=400)
    try:
        import uuid as _uuid

        idea_uuid = _uuid.UUID(str(idea_id))
    except (ValueError, TypeError):
        return api_error("idea_id is invalid.", status_code=400)
    idea = Idea.query.filter_by(id=idea_uuid).first()
    if idea is None or str(idea.instance_id) != str(instance_id):
        return api_error("Idea not found.", status_code=404)

    existing = Bookmark.query.filter_by(user_id=user.id, idea_id=idea.id).first()
    if existing is None:
        label = body.get("label")
        row = Bookmark(
            user_id=user.id,
            instance_id=instance_id,
            idea_id=idea.id,
            label=str(label)[:120] if label else None,
        )
        db.session.add(row)
        _set_all_subscriptions(user.id, instance_id, enabled=True)
        db.session.commit()
        existing = row
    return api_ok({"bookmark": existing.to_dict(), "bookmarked": True})


@bp.route("/bookmarks/<uuid:idea_id>", methods=["DELETE"])
@token_required
def delete_bookmark(user: Any, idea_id: Any) -> Any:
    instance_id = current_instance_id()
    query = Bookmark.query.filter_by(user_id=user.id, idea_id=idea_id)
    if instance_id is not None:
        query = query.filter_by(instance_id=instance_id)
    row = query.first()
    if row is None:
        return api_error("Bookmark not found.", status_code=404)
    db.session.delete(row)
    db.session.flush()
    remaining = Bookmark.query.filter_by(
        user_id=user.id, instance_id=row.instance_id
    ).count()
    if remaining == 0:
        _set_all_subscriptions(user.id, row.instance_id, enabled=False)
    db.session.commit()
    return api_ok({"bookmarked": False})
