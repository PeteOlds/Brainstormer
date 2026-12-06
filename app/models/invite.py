"""Instance invite tokens (single-use, short-lived)."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from typing import Any

from app.extensions import db
from app.models.types import GUID


class InviteToken(db.Model):  # type: ignore[name-defined]
    __tablename__ = "invite_tokens"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    instance_id = db.Column(
        GUID(),
        db.ForeignKey("instances.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email = db.Column(db.String(255), nullable=False, index=True)
    role = db.Column(db.String(20), nullable=False, default="USER")
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    invited_by = db.Column(
        GUID(),
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    @classmethod
    def hash_token(cls, raw: str) -> str:
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @classmethod
    def create(
        cls,
        *,
        instance_id: Any,
        email: str,
        role: str,
        invited_by: Any = None,
        hours: int = 72,
    ) -> tuple[str, "InviteToken"]:
        raw = secrets.token_urlsafe(32)
        row = cls(
            instance_id=instance_id,
            email=email.strip().lower(),
            role=role,
            token_hash=cls.hash_token(raw),
            invited_by=invited_by,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=hours),
        )
        db.session.add(row)
        return raw, row

    def is_valid(self) -> bool:
        from app.models.types import ensure_aware

        return self.used_at is None and ensure_aware(self.expires_at) > datetime.now(
            timezone.utc
        )

    def mark_used(self) -> None:
        self.used_at = datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "instance_id": str(self.instance_id),
            "email": self.email,
            "role": self.role,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "used_at": self.used_at.isoformat() if self.used_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
