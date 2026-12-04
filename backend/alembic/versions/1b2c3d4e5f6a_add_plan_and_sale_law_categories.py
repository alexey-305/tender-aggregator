"""Add plan schedule and sale tender law categories.

Revision ID: 1b2c3d4e5f6a
Revises: 0a1b2c3d4e5f
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op

revision: str = "1b2c3d4e5f6a"
down_revision: Union[str, None] = "0a1b2c3d4e5f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE tender_law ADD VALUE IF NOT EXISTS 'план-график'")
    op.execute("ALTER TYPE tender_law ADD VALUE IF NOT EXISTS 'торги по продаже'")


def downgrade() -> None:
    # PostgreSQL не поддерживает безопасное удаление отдельных значений ENUM.
    pass
