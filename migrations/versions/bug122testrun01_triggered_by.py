"""test_runs: add triggered_by

Revision ID: bug122testrun01
Revises: bug117enum01
Create Date: 2026-12-16

BUG.122: auto-verify test runs are tagged so verification can enqueue
exactly one per written version (Re-verify must not spam test runs).
"""
from alembic import op
import sqlalchemy as sa

revision = "bug122testrun01"
down_revision = "bug117enum01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "test_runs",
        sa.Column(
            "triggered_by",
            sa.String(length=30),
            nullable=False,
            server_default="manual",
        ),
    )


def downgrade():
    op.drop_column("test_runs", "triggered_by")
