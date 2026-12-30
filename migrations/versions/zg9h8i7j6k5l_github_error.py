"""releases: record a scrubbed GitHub push failure (BUG.189)

Revision ID: zg9h8i7j6k5l
Revises: req134roles01

GitHub push failures used to be logged only on the worker, leaving the
Scale tab with no clue why a push did nothing. ``github_error`` stores a
plain-language, credential-scrubbed reason on the release and is cleared
on a successful push or when a new push starts.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "zg9h8i7j6k5l"
down_revision = "req134roles01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("releases", sa.Column("github_error", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("releases", "github_error")
