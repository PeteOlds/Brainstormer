"""test_runs: link auto-verify runs to a written build version (BUG.194)

Revision ID: bug194test01
Revises: req151enum01

Auto-verify TestRuns were previously queued once per idea (count() == 0),
so the second written build of an idea waited forever for proof. Storing the
written SecondaryActionResult id on each TestRun scopes both enqueueing and
proof to the exact build version.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.types import GUID

revision = "bug194test01"
down_revision = "req151enum01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "test_runs",
        sa.Column("build_version_id", GUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_test_runs_build_version",
        "test_runs",
        "secondary_action_results",
        ["build_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_test_runs_build_version_id", "test_runs", ["build_version_id"]
    )


def downgrade():
    op.drop_index("ix_test_runs_build_version_id", table_name="test_runs")
    op.drop_constraint("fk_test_runs_build_version", "test_runs", type_="foreignkey")
    op.drop_column("test_runs", "build_version_id")
