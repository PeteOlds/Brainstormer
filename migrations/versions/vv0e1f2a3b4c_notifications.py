"""Add notifications and subscriptions.

Revision ID: vv0e1f2a3b4c
Revises: uu9d0e1f2a3b
"""

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID

revision = "vv0e1f2a3b4c"
down_revision = "uu9d0e1f2a3b"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "notifications",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("instance_id", GUID(), nullable=False),
        sa.Column("recipient_id", GUID(), nullable=False),
        sa.Column("actor_id", GUID(), nullable=True),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("entity_type", sa.String(length=30), nullable=False),
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["instance_id"], ["instances.id"]),
        sa.ForeignKeyConstraint(["recipient_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, cols in (
        ("ix_notifications_instance_id", ["instance_id"]),
        ("ix_notifications_recipient_id", ["recipient_id"]),
        ("ix_notifications_created_at", ["created_at"]),
    ):
        op.create_index(name, "notifications", cols, unique=False)
    op.create_table(
        "notification_subscriptions",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("instance_id", GUID(), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["instance_id"], ["instances.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "instance_id", "event_type", name="uq_notification_subscription"
        ),
    )
    op.create_index(
        "ix_notification_subscriptions_instance_id",
        "notification_subscriptions",
        ["instance_id"],
        unique=False,
    )


def downgrade():
    op.drop_index(
        "ix_notification_subscriptions_instance_id",
        table_name="notification_subscriptions",
    )
    op.drop_table("notification_subscriptions")
    for name in (
        "ix_notifications_created_at",
        "ix_notifications_recipient_id",
        "ix_notifications_instance_id",
    ):
        op.drop_index(name, table_name="notifications")
    op.drop_table("notifications")
