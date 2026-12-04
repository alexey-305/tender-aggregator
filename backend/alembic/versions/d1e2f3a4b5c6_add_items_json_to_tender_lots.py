"""store all structured procurement items within 223-FZ lots

Revision ID: d1e2f3a4b5c6
Revises: 0a1b2c3d4e5f
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, None] = "0a1b2c3d4e5f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tender_lots", sa.Column("items", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("tender_lots", "items")
