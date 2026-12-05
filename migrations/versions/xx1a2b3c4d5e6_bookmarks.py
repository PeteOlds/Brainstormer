"""Add bookmarks table.

Revision ID: xx1a2b3c4d5e6
Revises: ww0e1f2a3b4c
"""

import sqlalchemy as sa
from alembic import op

from app.models.types import GUID

revision = "xx1a2b3c4d5e6"
down_revision = "ww0e1f2a3b4c"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "bookmarks",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("instance_id", GUID(), nullable=False),
        sa.Column("idea_id", GUID(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["idea_id"], ["ideas.id"]),
        sa.ForeignKeyConstraint(["instance_id"], ["instances.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "idea_id", name="uq_bookmark_user_idea"),
    )
    op.create_index("ix_bookmarks_user_id", "bookmarks", ["user_id"], unique=False)
    op.create_index(
        "ix_bookmarks_instance_id", "bookmarks", ["instance_id"], unique=False
    )
    op.create_index("ix_bookmarks_idea_id", "bookmarks", ["idea_id"], unique=False)


def downgrade():
    op.drop_index("ix_bookmarks_idea_id", table_name="bookmarks")
    op.drop_index("ix_bookmarks_instance_id", table_name="bookmarks")
    op.drop_index("ix_bookmarks_user_id", table_name="bookmarks")
    op.drop_table("bookmarks")
