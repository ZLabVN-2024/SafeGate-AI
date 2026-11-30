"""hồ sơ học sinh: giới tính, ngày sinh, phụ huynh, ghi chú

Revision ID: b7d21c4e9f10
Revises: aabf6e643e4c
Create Date: 2026-10-27 17:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d21c4e9f10"
down_revision: str | Sequence[str] | None = "aabf6e643e4c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("persons", sa.Column("gender", sa.String(length=10), nullable=True))
    op.add_column("persons", sa.Column("birth_date", sa.Date(), nullable=True))
    op.add_column("persons", sa.Column("guardian_name", sa.String(length=200), nullable=True))
    op.add_column("persons", sa.Column("guardian_phone", sa.String(length=30), nullable=True))
    op.add_column("persons", sa.Column("note", sa.String(length=500), nullable=True))


def downgrade() -> None:
    for c in ("note", "guardian_phone", "guardian_name", "birth_date", "gender"):
        op.drop_column("persons", c)
