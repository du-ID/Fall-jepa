"""add live session camera_id

Revision ID: c4d5e6f7a8b9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-04 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("live_sessions")}
    if "camera_id" not in columns:
        op.add_column("live_sessions", sa.Column("camera_id", sa.String(length=36), nullable=True))
    indexes = {index["name"] for index in inspector.get_indexes("live_sessions")}
    if "ix_live_sessions_camera_id" not in indexes:
        op.create_index("ix_live_sessions_camera_id", "live_sessions", ["camera_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    indexes = {index["name"] for index in inspector.get_indexes("live_sessions")}
    if "ix_live_sessions_camera_id" in indexes:
        op.drop_index("ix_live_sessions_camera_id", table_name="live_sessions")
    op.drop_column("live_sessions", "camera_id")