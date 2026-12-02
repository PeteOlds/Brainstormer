"""In-app notifications and per-user subscriptions."""

import uuid
from datetime import datetime, timezone

from app.extensions import db
from app.models.types import GUID

EVENT_TYPES = (
    "new_idea",
    "idea_update",
    "new_comment",
    "new_release",
    "new_analysis",
    "verification_failed",
)


class Notification(db.Model):  # type: ignore[name-defined]
    __tablename__ = "notifications"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    instance_id = db.Column(
        GUID(), db.ForeignKey("instances.id"), nullable=False, index=True
    )
    recipient_id = db.Column(
        GUID(), db.ForeignKey("users.id"), nullable=False, index=True
    )
    actor_id = db.Column(GUID(), db.ForeignKey("users.id"), nullable=True)
    event_type = db.Column(db.String(30), nullable=False)
    entity_type = db.Column(db.String(30), nullable=False)
    entity_id = db.Column(db.String(36), nullable=False)
    payload = db.Column(db.JSON, nullable=False, default=dict)
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    def to_dict(self):
        return {
            "id": str(self.id),
            "event_type": self.event_type,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "payload": self.payload or {},
            "read_at": self.read_at.isoformat() if self.read_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class NotificationSubscription(db.Model):  # type: ignore[name-defined]
    __tablename__ = "notification_subscriptions"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(GUID(), db.ForeignKey("users.id"), nullable=False)
    instance_id = db.Column(
        GUID(), db.ForeignKey("instances.id"), nullable=False, index=True
    )
    event_type = db.Column(db.String(30), nullable=False)
    enabled = db.Column(db.Boolean, default=True, nullable=False)

    __table_args__ = (
        db.UniqueConstraint(
            "user_id", "instance_id", "event_type", name="uq_notification_subscription"
        ),
    )
