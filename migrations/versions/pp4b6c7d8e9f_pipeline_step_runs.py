"""Link full-pipeline child runs to their tracking run.

Revision ID: pp4b6c7d8e9f
Revises: oo5f6a7b8c9d
"""

from alembic import op
import sqlalchemy as sa

from app.models.types import GUID

revision = "pp4b6c7d8e9f"
down_revision = "oo5f6a7b8c9d"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "prompt_runs",
        sa.Column("parent_run_id", GUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_prompt_runs_parent_run",
        "prompt_runs",
        "prompt_runs",
        ["parent_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_prompt_runs_parent_run_id", "prompt_runs", ["parent_run_id"], unique=False
    )


def downgrade():
    op.drop_index("ix_prompt_runs_parent_run_id", table_name="prompt_runs")
    op.drop_constraint("fk_prompt_runs_parent_run", "prompt_runs", type_="foreignkey")
    op.drop_column("prompt_runs", "parent_run_id")
