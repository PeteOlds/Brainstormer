"""Add run attribution to AI spend ledger.

Revision ID: ww0e1f2a3b4c
Revises: vv0e1f2a3b4c
"""

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID

revision = "ww0e1f2a3b4c"
down_revision = "vv0e1f2a3b4c"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "ai_spend_ledger",
        sa.Column(
            "run_id",
            GUID(),
            sa.ForeignKey("prompt_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_ai_spend_ledger_run_id",
        "ai_spend_ledger",
        ["run_id"],
        unique=False,
    )


def downgrade():
    op.drop_index("ix_ai_spend_ledger_run_id", table_name="ai_spend_ledger")
    op.drop_column("ai_spend_ledger", "run_id")
