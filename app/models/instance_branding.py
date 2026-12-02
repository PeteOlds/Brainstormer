"""Per-instance branding assets for paid instances."""

import uuid

from app.extensions import db
from app.models.types import GUID


class InstanceBranding(db.Model):  # type: ignore[name-defined]
    __tablename__ = "instance_brandings"

    id = db.Column(GUID(), primary_key=True, default=uuid.uuid4)
    instance_id = db.Column(
        GUID(), db.ForeignKey("instances.id"), nullable=False, unique=True, index=True
    )
    logo_url = db.Column(db.String(300), nullable=True)
    icon_url = db.Column(db.String(300), nullable=True)
    stylesheet_url = db.Column(db.String(300), nullable=True)
    design_guide_url = db.Column(db.String(300), nullable=True)

    def to_dict(self):
        return {
            "logo_url": self.logo_url,
            "icon_url": self.icon_url,
            "stylesheet_url": self.stylesheet_url,
            "design_guide_url": self.design_guide_url,
        }
