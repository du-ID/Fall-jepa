"""bigint timestamps

Revision ID: 9a44f98122f2
Revises: 6999a811f2a3
Create Date: 2026-11-15 18:00:19.121299

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9a44f98122f2'
down_revision: Union[str, Sequence[str], None] = '6999a811f2a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (表名, 列名, 是否可空)：毫秒时间戳在 PostgreSQL 的 32 位 INTEGER 会溢出
TIMESTAMP_COLUMNS = (
    ("risk_state", "inferred_at", True),
    ("risk_samples", "inferred_at", False),
    ("events", "created_at", True),
    ("audit_logs", "occurred_at", False),
)


def upgrade() -> None:
    """Upgrade schema."""
    for table, column, nullable in TIMESTAMP_COLUMNS:
        with op.batch_alter_table(table) as batch_op:
            batch_op.alter_column(
                column,
                existing_type=sa.Integer(),
                type_=sa.BigInteger(),
                existing_nullable=nullable,
            )


def downgrade() -> None:
    """Downgrade schema."""
    for table, column, nullable in TIMESTAMP_COLUMNS:
        with op.batch_alter_table(table) as batch_op:
            batch_op.alter_column(
                column,
                existing_type=sa.BigInteger(),
                type_=sa.Integer(),
                existing_nullable=nullable,
            )
