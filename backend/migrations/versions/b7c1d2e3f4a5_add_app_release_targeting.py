"""add app release targeting

Revision ID: b7c1d2e3f4a5
Revises: 9a44f98122f2
Create Date: 2026-11-15 20:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b7c1d2e3f4a5"
down_revision: Union[str, Sequence[str], None] = "9a44f98122f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {
        column["name"] for column in sa.inspect(bind).get_columns("app_releases")
    }
    if "target_organization_ids" in columns and "rollout_plan" in columns:
        return
    with op.batch_alter_table("app_releases") as batch_op:
        if "target_organization_ids" not in columns:
            batch_op.add_column(
                sa.Column("target_organization_ids", sa.JSON(), nullable=True)
            )
        if "rollout_plan" not in columns:
            batch_op.add_column(sa.Column("rollout_plan", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("app_releases") as batch_op:
        batch_op.drop_column("rollout_plan")
        batch_op.drop_column("target_organization_ids")