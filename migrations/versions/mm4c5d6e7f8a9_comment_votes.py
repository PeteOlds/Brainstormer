"""Add comment votes to the votes table.

Revision ID: mm4c5d6e7f8a9
Revises: yy2b3c4d5e6f7
Branch labels: None
Depends on: None

"""

import sqlalchemy as sa
from alembic import op

from app.models.types import GUID

revision = "mm4c5d6e7f8a9"
down_revision = "yy2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "votes",
        sa.Column(
            "comment_id",
            GUID(),
            sa.ForeignKey("comments.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index("ix_votes_comment_id", "votes", ["comment_id"], unique=False)
    op.create_unique_constraint(
        "uq_user_comment_vote", "votes", ["user_id", "comment_id"]
    )


def downgrade():
    op.drop_constraint("uq_user_comment_vote", "votes", type_="unique")
    op.drop_index("ix_votes_comment_id", table_name="votes")
    op.drop_column("votes", "comment_id")
