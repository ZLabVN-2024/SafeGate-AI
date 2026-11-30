"""chỉ giữ ngày sinh trong hồ sơ (bỏ giới tính, phụ huynh, ghi chú)

Revision ID: c3e8a1f2d4b6
Revises: b7d21c4e9f10
Create Date: 2026-10-27 17:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3e8a1f2d4b6"
down_revision: str | Sequence[str] | None = "b7d21c4e9f10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DROPPED = ("gender", "guardian_name", "guardian_phone", "note")


def upgrade() -> None:
    for c in DROPPED:
        op.drop_column("persons", c)


def downgrade() -> None:
    op.add_column("persons", sa.Column("gender", sa.String(length=10), nullable=True))
    op.add_column("persons", sa.Column("guardian_name", sa.String(length=200), nullable=True))
    op.add_column("persons", sa.Column("guardian_phone", sa.String(length=30), nullable=True))
    op.add_column("persons", sa.Column("note", sa.String(length=500), nullable=True))
