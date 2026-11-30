"""Add artefact_embeddings for semantic search over Brief/Design/Build.

Revision ID: qq5f6a7b8c9d
Revises: pp4b6c7d8e9f
"""

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID

revision = "qq5f6a7b8c9d"
down_revision = "pp4b6c7d8e9f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "artefact_embeddings",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("idea_id", GUID(), nullable=False),
        sa.Column("action_type", sa.String(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["idea_id"], ["ideas.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "idea_id", "action_type", "version", name="uq_artefact_embedding"
        ),
    )
    op.create_index(
        "ix_artefact_embeddings_idea_id",
        "artefact_embeddings",
        ["idea_id"],
        unique=False,
    )


def downgrade():
    op.drop_index("ix_artefact_embeddings_idea_id", table_name="artefact_embeddings")
    op.drop_table("artefact_embeddings")
