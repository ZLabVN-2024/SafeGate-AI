"""hồ sơ thầy cô / nhân viên: chức vụ - bộ môn (persons.position)

Revision ID: d4a7e2b9c1f3
Revises: c3e8a1f2d4b6
Create Date: 2026-11-19 09:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4a7e2b9c1f3"
down_revision: str | Sequence[str] | None = "c3e8a1f2d4b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("persons", sa.Column("position", sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column("persons", "position")
