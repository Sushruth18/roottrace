"""action lease token and patch timestamp

Additive nullable columns on `actions` (`lease_token`, `patch_sent_at`) for
database-backed execution fencing and crash/stale reconciliation.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "actions", sa.Column("lease_token", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "actions",
        sa.Column("patch_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("actions", "patch_sent_at")
    op.drop_column("actions", "lease_token")
