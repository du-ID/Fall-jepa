"""add sustained risk alarm

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-11-16 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d2e3f4a5b6c7"
down_revision: Union[str, Sequence[str], None] = "c1d2e3f4a5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    alarm_columns = {column["name"] for column in inspector.get_columns("alarms")}
    rule_columns = {
        column["name"] for column in inspector.get_columns("alarm_rules")
    }

    with op.batch_alter_table("alarms") as batch_op:
        if "camera_id" not in alarm_columns:
            batch_op.add_column(sa.Column("camera_id", sa.String(length=36), nullable=True))
        if "trigger_type" not in alarm_columns:
            batch_op.add_column(
                sa.Column(
                    "trigger_type",
                    sa.String(length=16),
                    nullable=False,
                    server_default="EVENT",
                )
            )
        if "event_id" in alarm_columns:
            batch_op.alter_column(
                "event_id",
                existing_type=sa.String(length=36),
                nullable=True,
            )

    if "sustained_seconds" not in rule_columns:
        with op.batch_alter_table("alarm_rules") as batch_op:
            batch_op.add_column(
                sa.Column("sustained_seconds", sa.Integer(), nullable=True)
            )


def downgrade() -> None:
    with op.batch_alter_table("alarm_rules") as batch_op:
        batch_op.drop_column("sustained_seconds")
    with op.batch_alter_table("alarms") as batch_op:
        batch_op.drop_column("trigger_type")
        batch_op.drop_column("camera_id")
        batch_op.alter_column(
            "event_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )