"""actiontype: add BUILD_REVIEW

Revision ID: bug117enum01
Revises: bug109enum01
Create Date: 2026-12-15

BUILD_REVIEW was in the action registry and auto-queued after every
confirmed write, but never added to the Python ActionType enum or the
Postgres actiontype enum — storing a review result failed with
`invalid input value for enum actiontype: "BUILD_REVIEW"` (found in
the BUG.115 review of the six Site 90 bookmarked ideas; SQLite masked
it in tests). Applied live via psql autocommit first, then stamped;
see AGENTS.md Migrations.
"""
from alembic import op

revision = "bug117enum01"
down_revision = "bug109enum01"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TYPE actiontype ADD VALUE IF NOT EXISTS 'BUILD_REVIEW'")


def downgrade():
    # Postgres cannot drop enum values; requires recreate. No-op by design.
    pass
