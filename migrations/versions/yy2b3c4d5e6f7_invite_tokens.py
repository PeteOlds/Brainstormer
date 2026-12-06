"""Add invite_tokens table.

Revision ID: yy2b3c4d5e6f7
Revises: xx1a2b3c4d5e6
"""

import sqlalchemy as sa
from alembic import op

from app.models.types import GUID

revision = "yy2b3c4d5e6f7"
down_revision = "xx1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "invite_tokens",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("instance_id", GUID(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by", GUID(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["instance_id"], ["instances.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_invite_tokens_instance_id", "invite_tokens", ["instance_id"])
    op.create_index("ix_invite_tokens_email", "invite_tokens", ["email"])
    op.create_index("ix_invite_tokens_token_hash", "invite_tokens", ["token_hash"])
    op.create_index("ix_invite_tokens_invited_by", "invite_tokens", ["invited_by"])
    op.create_index("ix_invite_tokens_expires_at", "invite_tokens", ["expires_at"])


def downgrade():
    op.drop_index("ix_invite_tokens_expires_at", table_name="invite_tokens")
    op.drop_index("ix_invite_tokens_invited_by", table_name="invite_tokens")
    op.drop_index("ix_invite_tokens_token_hash", table_name="invite_tokens")
    op.drop_index("ix_invite_tokens_email", table_name="invite_tokens")
    op.drop_index("ix_invite_tokens_instance_id", table_name="invite_tokens")
    op.drop_table("invite_tokens")
