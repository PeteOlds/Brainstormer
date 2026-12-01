"""Add three analysis action types.

Revision ID: rr6a7b8c9d0e
Revises: qq5f6a7b8c9d
"""

from alembic import op

revision = "rr6a7b8c9d0e"
down_revision = "qq5f6a7b8c9d"
branch_labels = None
depends_on = None


def upgrade():
    for value in ("PRE_MORTEM", "INVERSION", "MOM_TEST"):
        op.execute(f"ALTER TYPE actiontype ADD VALUE IF NOT EXISTS '{value}'")


def downgrade():
    # Postgres cannot drop enum values. No-op by design.
    pass
