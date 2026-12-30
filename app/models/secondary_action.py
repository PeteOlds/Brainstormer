import uuid
from datetime import datetime, timezone
from enum import Enum

from app.extensions import db
from app.models.types import GUID


class ActionType(str, Enum):
    REFINE = "REFINE"
    COMPETITORS = "COMPETITORS"
    FEASIBILITY_SCORE = "FEASIBILITY_SCORE"
    FIVE_FORCES = "FIVE_FORCES"
    PESTEL = "PESTEL"
    PRD_DOC = "PRD_DOC"
    VRIO = "VRIO"
    THREE_CS = "THREE_CS"
    MARKET_SIZING = "MARKET_SIZING"
    BUSINESS_MODEL_CANVAS = "BUSINESS_MODEL_CANVAS"
    UNIT_ECONOMICS = "UNIT_ECONOMICS"
    HYPOTHESIS_TEST = "HYPOTHESIS_TEST"
    GTM_STRATEGY = "GTM_STRATEGY"
    DESIGN_DOC = "DESIGN_DOC"
    BUILD_CODE = "BUILD_CODE"
    PRE_MORTEM = "PRE_MORTEM"
    INVERSION = "INVERSION"
    MOM_TEST = "MOM_TEST"
    USER_STORIES = "USER_STORIES"
    VALUE_PROPOSITION_CANVAS = "VALUE_PROPOSITION_CANVAS"
    SWOT = "SWOT"
    REGULATORY = "REGULATORY"
    RISK_REGISTER = "RISK_REGISTER"
    BUILD_REVIEW = "BUILD_REVIEW"
    BUILD_AUDIT = "BUILD_AUDIT"


class SecondaryActionResult(db.Model):
    __tablename__ = "secondary_action_results"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    instance_id = db.Column(
        GUID(), db.ForeignKey("instances.id"), nullable=True, index=True
    )
    idea_id = db.Column(
        GUID(),
        db.ForeignKey("ideas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action_type = db.Column(db.Enum(ActionType), nullable=False)
    model_used = db.Column(db.String(100), nullable=False)
    result_data = db.Column(db.JSON, nullable=False)
    executed_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    # Document versioning (PRD/DESIGN_DOC): recreate/edit append a new
    # version and flip is_current instead of deleting history, so
    # per-document comment threads stay pinned to their version.
    version = db.Column(db.Integer, default=1, nullable=False)
    is_current = db.Column(db.Boolean, default=True, nullable=False, index=True)
    edited_by_id = db.Column(GUID(), db.ForeignKey("users.id"), nullable=True)
    # Human answers to the previous version's open questions (PRD flow).
    # Stored verbatim so they survive regeneration; NULL when none given.
    answers = db.Column(db.JSON, nullable=True)
    # Run context for Recreate defaults and audit: which skills/guidelines
    # were injected into the prompt that produced this version.
    skills_used = db.Column(db.JSON, nullable=True)
    guidelines_used = db.Column(db.JSON, nullable=True)
    # Build target this version was previewed/written for (BUILD_CODE).
    # Plain GUID, no FK: deleting a target must not cascade doc history;
    # the write path re-validates and fails clearly when it is gone.
    target_id = db.Column(GUID(), nullable=True)
    target_name = db.Column(db.String(200), nullable=True)
    # Provider that served this version (Recreate pre-selects it).
    provider_used = db.Column(db.String(20), nullable=True)

    def to_dict(self):
        return {
            "id": str(self.id),
            "idea_id": str(self.idea_id),
            "action_type": self.action_type.value,
            "model_used": self.model_used,
            "output": self.result_data,
            "version": self.version,
            "is_current": self.is_current,
            "edited_by_id": str(self.edited_by_id) if self.edited_by_id else None,
            "answers": self.answers or [],
            "skills_used": self.skills_used or [],
            "guidelines_used": self.guidelines_used or [],
            "provider_used": self.provider_used or None,
            "target_id": str(self.target_id) if self.target_id else None,
            "target_name": self.target_name or None,
            "executed_at": self.executed_at.isoformat() if self.executed_at else None,
        }

    def __repr__(self):
        return f"<SecondaryActionResult {self.action_type} for idea {self.idea_id}>"
