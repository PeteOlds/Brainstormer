"""Add USER_STORIES action type.

Revision ID: uu9d0e1f2a3b
Revises: tt8c9d0e1f2a
"""

from alembic import op

revision = "uu9d0e1f2a3b"
down_revision = "tt8c9d0e1f2a"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TYPE actiontype ADD VALUE IF NOT EXISTS 'USER_STORIES'")


def downgrade():
    pass
