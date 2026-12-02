"""Add idea_documents for versioned generated docs.

Revision ID: tt8c9d0e1f2a
Revises: ss7b8c9d0e1f
"""

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID

revision = "tt8c9d0e1f2a"
down_revision = "ss7b8c9d0e1f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "idea_documents",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("instance_id", GUID(), nullable=True),
        sa.Column("idea_id", GUID(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("created_by_id", GUID(), nullable=True),
        sa.Column("updated_by_id", GUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("regenerated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["idea_id"], ["ideas.id"]),
        sa.ForeignKeyConstraint(["instance_id"], ["instances.id"]),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idea_id", "kind", "version", name="uq_idea_document"),
    )
    op.create_index(
        "ix_idea_documents_idea_id", "idea_documents", ["idea_id"], unique=False
    )
    op.create_index(
        "ix_idea_documents_is_current", "idea_documents", ["is_current"], unique=False
    )
    op.create_index(
        "ix_idea_documents_instance_id",
        "idea_documents",
        ["instance_id"],
        unique=False,
    )


def downgrade():
    op.drop_index("ix_idea_documents_instance_id", table_name="idea_documents")
    op.drop_index("ix_idea_documents_is_current", table_name="idea_documents")
    op.drop_index("ix_idea_documents_idea_id", table_name="idea_documents")
    op.drop_table("idea_documents")
