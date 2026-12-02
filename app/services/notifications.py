"""Event fan-out for in-app notifications.

All writes are instance-scoped. Users are notified by default; an explicit
disabled subscription row opts them out. The actor never receives their own
event.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.extensions import db


def is_subscribed(user_id: Any, instance_id: Any, event_type: str) -> bool:
    from app.models import NotificationSubscription

    row = NotificationSubscription.query.filter_by(
        user_id=user_id, instance_id=instance_id, event_type=event_type
    ).first()
    return True if row is None else bool(row.enabled)


def emit(
    instance_id: Any,
    event_type: str,
    entity_type: str,
    entity_id: Any,
    payload: dict | None = None,
    actor_id: Any = None,
) -> int:
    """Create one notification per subscribed instance member."""
    from app.models import EVENT_TYPES, Membership, Notification

    if event_type not in EVENT_TYPES or instance_id is None:
        return 0
    recipients = [
        m.user_id
        for m in Membership.query.filter_by(instance_id=instance_id).all()
        if m.user_id != actor_id and is_subscribed(m.user_id, instance_id, event_type)
    ]
    created = 0
    for user_id in recipients:
        db.session.add(
            Notification(
                instance_id=instance_id,
                recipient_id=user_id,
                actor_id=actor_id,
                event_type=event_type,
                entity_type=entity_type,
                entity_id=(
                    str(uuid.UUID(str(entity_id)))
                    if _is_uuid(entity_id)
                    else str(entity_id)[:36]
                ),
                payload=dict(payload or {}),
            )
        )
        created += 1
    if created:
        db.session.commit()
    return created


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False
