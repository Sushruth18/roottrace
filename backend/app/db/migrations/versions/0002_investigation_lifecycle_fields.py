"""investigation lifecycle fields

Additive nullable/defaulted columns on investigations (`reason`, `trigger`,
`candidates`).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("investigations", sa.Column("reason", sa.Text(), nullable=True))
    op.add_column(
        "investigations", sa.Column("trigger", sa.String(length=16), nullable=True)
    )
    op.add_column(
        "investigations",
        sa.Column(
            "candidates",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("investigations", "candidates")
    op.drop_column("investigations", "trigger")
    op.drop_column("investigations", "reason")
