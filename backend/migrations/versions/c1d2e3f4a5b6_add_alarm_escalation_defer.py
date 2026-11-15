"""add alarm escalation levels and defer fields

Revision ID: c1d2e3f4a5b6
Revises: b7c1d2e3f4a5
Create Date: 2026-11-15 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, Sequence[str], None] = "b7c1d2e3f4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("alarm_rules") as batch_op:
        batch_op.add_column(sa.Column("escalation_levels", sa.JSON(), nullable=True))
    with op.batch_alter_table("alarms") as batch_op:
        batch_op.add_column(
            sa.Column("deferred_until", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("defer_reason", sa.String(length=256), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("alarms") as batch_op:
        batch_op.drop_column("defer_reason")
        batch_op.drop_column("deferred_until")
    with op.batch_alter_table("alarm_rules") as batch_op:
        batch_op.drop_column("escalation_levels")