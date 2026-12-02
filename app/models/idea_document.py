"""Versioned documents attached to an idea (generated or hand-edited)."""

import uuid
from datetime import datetime, timezone

from app.extensions import db
from app.models.types import GUID


class IdeaDocument(db.Model):  # type: ignore[name-defined]
    __tablename__ = "idea_documents"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    instance_id = db.Column(
        GUID(), db.ForeignKey("instances.id"), nullable=True, index=True
    )
    idea_id = db.Column(GUID(), db.ForeignKey("ideas.id"), nullable=False, index=True)
    kind = db.Column(db.String(30), nullable=False)
    version = db.Column(db.Integer, default=1, nullable=False)
    is_current = db.Column(db.Boolean, default=True, nullable=False, index=True)
    content = db.Column(db.JSON, nullable=False, default=dict)
    created_by_id = db.Column(GUID(), db.ForeignKey("users.id"), nullable=True)
    updated_by_id = db.Column(GUID(), db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    regenerated_at = db.Column(db.DateTime(timezone=True), nullable=True)

    __table_args__ = (
        db.UniqueConstraint("idea_id", "kind", "version", name="uq_idea_document"),
    )

    def to_dict(self):
        return {
            "id": str(self.id),
            "kind": self.kind,
            "version": self.version,
            "is_current": self.is_current,
            "content": self.content or {},
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "regenerated_at": (
                self.regenerated_at.isoformat() if self.regenerated_at else None
            ),
        }
