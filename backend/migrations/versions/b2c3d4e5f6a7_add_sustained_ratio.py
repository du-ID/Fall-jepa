"""add alarm_rule sustained_min_hit_ratio

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-03 20:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("alarm_rules")}
    if "sustained_min_hit_ratio" not in columns:
        op.add_column(
            "alarm_rules",
            sa.Column("sustained_min_hit_ratio", sa.Float(), nullable=False, server_default="1.0"),
        )


def downgrade() -> None:
    op.drop_column("alarm_rules", "sustained_min_hit_ratio")