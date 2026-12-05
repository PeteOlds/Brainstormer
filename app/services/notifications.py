"""Event fan-out for in-app notifications, email and Slack.

All writes are instance-scoped. Users are notified by default; an explicit
disabled subscription row opts them out. The actor never receives their own
event.

REQ.070: every created notification also fans out to the email channel and,
for idea-scoped events, the Slack channel — best effort. Delivery failures
are logged and never fail the in-app notification write.
"""

from __future__ import annotations

import uuid
from typing import Any

import structlog

from app.extensions import db

logger = structlog.get_logger()


def is_subscribed(user_id: Any, instance_id: Any, event_type: str) -> bool:
    from app.models import NotificationSubscription

    row = NotificationSubscription.query.filter_by(
        user_id=user_id, instance_id=instance_id, event_type=event_type
    ).first()
    return True if row is None else bool(row.enabled)


_EVENT_SUBJECTS = {
    "new_idea": "New idea",
    "idea_update": "Idea update",
    "new_comment": "New comment",
    "new_release": "New release",
    "new_analysis": "New analysis ready",
    "verification_failed": "Verification failed",
}


def _subject_for(event_type: str) -> str:
    return _EVENT_SUBJECTS.get(event_type, event_type.replace("_", " ").title())


def _body_for(
    event_type: str,
    entity_type: Any,
    entity_id: Any,
    payload: dict | None,
) -> str:
    return (
        f"{event_type.replace('_', ' ')} — {entity_type} {entity_id}: "
        f"{payload or {}}"
    )


def _deliver_email(
    user_id: Any,
    event_type: str,
    entity_type: Any,
    entity_id: Any,
    payload: dict | None,
) -> None:
    from app.models import User
    from app.services.email import send_email

    user = db.session.get(User, user_id) if user_id is not None else None
    if user is None or not getattr(user, "email", None):
        return
    subject = _subject_for(event_type)
    text_body = _body_for(event_type, entity_type, entity_id, payload)
    try:
        send_email(to=str(user.email), subject=subject, text_body=text_body)
    except Exception as exc:
        logger.warning(
            "notification_email_failed",
            user_id=str(user_id),
            event_type=event_type,
            error=f"{type(exc).__name__}: {str(exc)[:200]}",
        )


def _deliver_slack(
    instance_id: Any,
    event_type: str,
    entity_type: Any,
    entity_id: Any,
) -> None:
    if event_type not in ("new_idea", "idea_update", "new_comment", "new_analysis"):
        return
    if entity_type != "idea":
        return
    from app.models import Idea, SlackPost
    from app.services import slack_service

    idea_ref = str(entity_id)
    idea = None
    if _is_uuid(entity_id):
        idea = db.session.get(Idea, uuid.UUID(idea_ref))
    else:
        idea = Idea.query.filter_by(reference_code=idea_ref).first()
    if idea is None:
        return
    post = (
        SlackPost.query.filter_by(idea_id=idea.id, instance_id=instance_id).first()
        if instance_id is not None
        else SlackPost.query.filter_by(idea_id=idea.id).first()
    )
    if post is None:
        return
    idea_dict = {
        "id": str(idea.id),
        "reference_code": idea.reference_code,
        "prompt_title": idea.prompt_title,
        "summary": (idea.excerpt() or "")[:280],
        "status": str(idea.status.value) if idea.status is not None else "",
    }
    try:
        slack_service.post_idea(
            post.channel_id, idea_dict, app_base_url="http://localhost:8000"
        )
    except Exception as exc:
        logger.warning(
            "notification_slack_failed",
            event_type=event_type,
            idea_id=str(idea.id),
            error=f"{type(exc).__name__}: {str(exc)[:200]}",
        )


def _deliver(
    user_id: Any,
    instance_id: Any,
    event_type: str,
    entity_type: Any,
    entity_id: Any,
    payload: dict | None,
) -> None:
    _deliver_email(user_id, event_type, entity_type, entity_id, payload)
    _deliver_slack(instance_id, event_type, entity_type, entity_id)


def emit(
    instance_id: Any,
    event_type: str,
    entity_type: str,
    entity_id: Any,
    payload: dict | None = None,
    actor_id: Any = None,
) -> int:
    """Create one notification per subscribed instance member.

    The write fans out to in-app (this row), email and Slack channels.
    """
    from app.models import EVENT_TYPES, Membership, Notification

    if event_type not in EVENT_TYPES or instance_id is None:
        return 0
    recipients = [
        m.user_id
        for m in Membership.query.filter_by(instance_id=instance_id).all()
        if m.user_id != actor_id and is_subscribed(m.user_id, instance_id, event_type)
    ]
    created = 0
    delivered = []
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
        delivered.append((user_id, event_type, entity_type, entity_id, payload))
    if created:
        db.session.commit()
    for user_id, event_type, entity_type, entity_id, payload in delivered:
        _deliver(user_id, instance_id, event_type, entity_type, entity_id, payload)
    return created


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False
