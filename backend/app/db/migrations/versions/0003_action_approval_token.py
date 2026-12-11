"""action approval token columns

Additive nullable columns on `actions` (`approval_token`,
`approval_token_expires_at`) for atomic single-use execution claim.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("actions", sa.Column("approval_token", sa.Text(), nullable=True))
    op.add_column(
        "actions",
        sa.Column(
            "approval_token_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("actions", "approval_token_expires_at")
    op.drop_column("actions", "approval_token")
