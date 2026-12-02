"""Notification inbox and subscription APIs."""

from flask import Blueprint, request

from app.extensions import db
from app.models import EVENT_TYPES, Notification, NotificationSubscription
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
