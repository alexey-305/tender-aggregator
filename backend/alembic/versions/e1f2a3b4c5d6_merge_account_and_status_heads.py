"""merge the account/workboard and tender-status migration heads

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5, f4a5b6c7d8e9
Create Date: 2026-12-03
"""
from typing import Sequence, Union

revision: str = "e1f2a3b4c5d6"
down_revision: Union[str, Sequence[str], None] = ("d0e1f2a3b4c5", "f4a5b6c7d8e9")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
