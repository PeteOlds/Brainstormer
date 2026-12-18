"""Per-instance capability model roles (REQ.134).

Four roles — code, analysis, chat, utility — replace lifecycle-stage model
selection for secondary actions, chat, diagnosis and release steps. Embedding
models stay on the existing provider configuration and are not a role.

Resolution order (see app/services/model_routing.py): explicit per-run
override > release config > role row > stage row (legacy fallback) > prompt
config > hardcoded default. Null fields inherit from the next layer.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from app.extensions import db
from app.models.types import GUID

MODEL_ROLES = ("code", "analysis", "chat", "utility")


class ModelRoleConfig(db.Model):  # type: ignore[name-defined]
    __tablename__ = "model_role_configs"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    instance_id = db.Column(
        GUID(),
        db.ForeignKey("instances.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = db.Column(db.String(20), nullable=False)
    provider = db.Column(db.String(20), nullable=True)
    model_name = db.Column(db.String(100), nullable=True)
    fallback_model = db.Column(db.String(100), nullable=True)
    temperature = db.Column(db.Float, nullable=True)
    top_p = db.Column(db.Float, nullable=True)
    num_predict = db.Column(db.Integer, nullable=True)
    num_ctx = db.Column(db.Integer, nullable=True)
    skills = db.Column(db.JSON, default=list)
    guidelines = db.Column(db.JSON, default=list)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        db.UniqueConstraint("instance_id", "role", name="uq_instance_model_role"),
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "instance_id": str(self.instance_id),
            "role": self.role,
            "provider": self.provider,
            "model_name": self.model_name,
            "fallback_model": self.fallback_model,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "num_predict": self.num_predict,
            "num_ctx": self.num_ctx,
            "skills": list(self.skills or []),
            "guidelines": list(self.guidelines or []),
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ModelRoleConfig {self.instance_id}:{self.role}>"
