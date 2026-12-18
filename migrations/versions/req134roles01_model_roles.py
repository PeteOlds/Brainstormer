"""model_role_configs: per-instance capability model roles (REQ.134)

Revision ID: req134roles01
Revises: bug122testrun01
Create Date: 2026-12-18

Adds ``model_role_configs`` (one row per instance + role) and seeds the
recommended defaults for every existing instance (Template, Production,
Site 90): code -> qwen2.5-coder:14b with a 7b-instruct fallback; analysis,
chat and utility -> gemma3:latest. Rows are editable configuration; no
existing data changes.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

from app.models.types import GUID

revision = "req134roles01"
down_revision = "bug122testrun01"
branch_labels = None
depends_on = None

# (role, provider, model_name, fallback_model)
SEED_ROLES = (
    ("code", "ollama", "qwen2.5-coder:14b", "qwen2.5-coder:7b-instruct"),
    ("analysis", "ollama", "gemma3:latest", None),
    ("chat", "ollama", "gemma3:latest", None),
    ("utility", "ollama", "gemma3:latest", None),
)


def upgrade():
    op.create_table(
        "model_role_configs",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("instance_id", GUID(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=True),
        sa.Column("model_name", sa.String(length=100), nullable=True),
        sa.Column("fallback_model", sa.String(length=100), nullable=True),
        sa.Column("temperature", sa.Float(), nullable=True),
        sa.Column("top_p", sa.Float(), nullable=True),
        sa.Column("num_predict", sa.Integer(), nullable=True),
        sa.Column("num_ctx", sa.Integer(), nullable=True),
        sa.Column("skills", sa.JSON(), nullable=True),
        sa.Column("guidelines", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["instance_id"], ["instances.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instance_id", "role", name="uq_instance_model_role"),
    )
    op.create_index(
        "ix_model_role_configs_instance_id",
        "model_role_configs",
        ["instance_id"],
        unique=False,
    )

    bind = op.get_bind()
    now = datetime.now(timezone.utc)
    role_table = sa.table(
        "model_role_configs",
        sa.column("id", GUID()),
        sa.column("instance_id", GUID()),
        sa.column("role", sa.String()),
        sa.column("provider", sa.String()),
        sa.column("model_name", sa.String()),
        sa.column("fallback_model", sa.String()),
        sa.column("temperature", sa.Float()),
        sa.column("top_p", sa.Float()),
        sa.column("num_predict", sa.Integer()),
        sa.column("num_ctx", sa.Integer()),
        sa.column("skills", sa.JSON()),
        sa.column("guidelines", sa.JSON()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    instance_rows = bind.execute(sa.text("SELECT id FROM instances")).fetchall()
    for (raw_instance_id,) in instance_rows:
        instance_id = uuid.UUID(str(raw_instance_id))
        for role, provider, model_name, fallback_model in SEED_ROLES:
            bind.execute(
                role_table.insert().values(
                    id=uuid.uuid4(),
                    instance_id=instance_id,
                    role=role,
                    provider=provider,
                    model_name=model_name,
                    fallback_model=fallback_model,
                    skills=[],
                    guidelines=[],
                    created_at=now,
                    updated_at=now,
                )
            )


def downgrade():
    op.drop_index("ix_model_role_configs_instance_id", table_name="model_role_configs")
    op.drop_table("model_role_configs")
