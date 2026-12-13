"""actiontype: add REQ.103-107 values (VPC/SWOT/UnitEconomics/Regulatory/Risk)

Revision ID: bug109enum01
Revises: mm4c5d6e7f8a9
Create Date: 2026-12-13

The REQ.103-107 secondary actions added Python enum members without a
migration or psql ADD VALUE, so persisting their results failed on
Postgres with `invalid input value for enum actiontype` (SQLite tests
stayed green). This migration is the permanent record; on the live
database the values were applied with psql autocommit first, then
stamped — `flask db upgrade` on an un-applied database must run these
outside a transaction too (see AGENTS.md Migrations).
"""
from alembic import op

revision = "bug109enum01"
down_revision = "mm4c5d6e7f8a9"
branch_labels = None
depends_on = None

VALUES = (
    "VALUE_PROPOSITION_CANVAS",
    "SWOT",
    "UNIT_ECONOMICS",
    "REGULATORY",
    "RISK_REGISTER",
)


def upgrade():
    for value in VALUES:
        op.execute(f"ALTER TYPE actiontype ADD VALUE IF NOT EXISTS '{value}'")


def downgrade():
    # Postgres cannot drop enum values; requires recreate. No-op by design.
    pass
