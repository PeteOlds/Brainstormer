"""actiontype: add BUILD_AUDIT

Revision ID: req151enum01
Revises: zg9h8i7j6k5l

BUILD_AUDIT is a fresh-context read-only diff reviewer on the analysis role
(REQ.151). On older Postgres, ALTER TYPE ... ADD VALUE cannot run inside a
transaction: apply ``ALTER TYPE actiontype ADD VALUE IF NOT EXISTS
'BUILD_AUDIT'`` via psql autocommit, then ``flask db stamp req151enum01``.
"""

from alembic import op

revision = "req151enum01"
down_revision = "zg9h8i7j6k5l"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TYPE actiontype ADD VALUE IF NOT EXISTS 'BUILD_AUDIT'")


def downgrade():
    # Postgres cannot drop enum values; requires recreate. No-op by design.
    pass
