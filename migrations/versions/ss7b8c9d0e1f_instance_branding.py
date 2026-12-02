"""Add instance_brandings for paid-instance assets.

Revision ID: ss7b8c9d0e1f
Revises: rr6a7b8c9d0e
"""

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID

revision = "ss7b8c9d0e1f"
down_revision = "rr6a7b8c9d0e"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "instance_brandings",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("instance_id", GUID(), nullable=False),
        sa.Column("logo_url", sa.String(length=300), nullable=True),
        sa.Column("icon_url", sa.String(length=300), nullable=True),
        sa.Column("stylesheet_url", sa.String(length=300), nullable=True),
        sa.Column("design_guide_url", sa.String(length=300), nullable=True),
        sa.ForeignKeyConstraint(["instance_id"], ["instances.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instance_id"),
    )
    op.create_index(
        "ix_instance_brandings_instance_id",
        "instance_brandings",
        ["instance_id"],
        unique=True,
    )


def downgrade():
    op.drop_index("ix_instance_brandings_instance_id", table_name="instance_brandings")
    op.drop_table("instance_brandings")
