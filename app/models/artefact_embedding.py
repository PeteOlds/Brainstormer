"""Embeddings for stored Brief/Design/Build results."""

import uuid
from datetime import datetime, timezone

from app.extensions import db
from app.models.types import GUID


class ArtefactEmbedding(db.Model):  # type: ignore[name-defined]
    __tablename__ = "artefact_embeddings"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    idea_id = db.Column(GUID(), db.ForeignKey("ideas.id"), nullable=False, index=True)
    action_type = db.Column(db.String(30), nullable=False)
    version = db.Column(db.Integer, nullable=False, default=1)
    embedding = db.Column(db.JSON, nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        db.UniqueConstraint(
            "idea_id", "action_type", "version", name="uq_artefact_embedding"
        ),
    )
