"""Idea bookmarks (per user, per instance)."""

import uuid
from datetime import datetime, timezone

from app.extensions import db
from app.models.types import GUID


class Bookmark(db.Model):  # type: ignore[name-defined]
    __tablename__ = "bookmarks"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(GUID(), db.ForeignKey("users.id"), nullable=False, index=True)
    instance_id = db.Column(
        GUID(), db.ForeignKey("instances.id"), nullable=False, index=True
    )
    idea_id = db.Column(GUID(), db.ForeignKey("ideas.id"), nullable=False, index=True)
    label = db.Column(db.String(120), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        db.UniqueConstraint("user_id", "idea_id", name="uq_bookmark_user_idea"),
    )

    def to_dict(self):
        return {
            "id": str(self.id),
            "idea_id": str(self.idea_id),
            "instance_id": str(self.instance_id),
            "label": self.label,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
