"""add device cameras and event feedback

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-11-26 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f4a5b6c7d8e9"
down_revision: Union[str, Sequence[str], None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    device_columns = {column["name"] for column in inspector.get_columns("devices")}
    event_columns = {column["name"] for column in inspector.get_columns("events")}

    with op.batch_alter_table("devices") as batch_op:
        if "cameras" not in device_columns:
            batch_op.add_column(sa.Column("cameras", sa.JSON(), nullable=True))

    with op.batch_alter_table("events") as batch_op:
        if "result" not in event_columns:
            batch_op.add_column(sa.Column("result", sa.String(length=16), nullable=True))
        if "feedback_notes" not in event_columns:
            batch_op.add_column(sa.Column("feedback_notes", sa.String(length=256), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("events") as batch_op:
        batch_op.drop_column("feedback_notes")
        batch_op.drop_column("result")
    with op.batch_alter_table("devices") as batch_op:
        batch_op.drop_column("cameras")