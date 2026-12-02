"""Unit-of-measure conversion master data (e.g. 1 BOX of A4 paper = 5 REAM).

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "uom_conversions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        # NULL item_code = applies to every item (e.g. 1 DOZ = 12 EA)
        sa.Column("item_code", sa.String(40)),
        sa.Column("from_uom", sa.String(10), nullable=False),
        sa.Column("to_uom", sa.String(10), nullable=False),
        sa.Column("factor", sa.Numeric(14, 6), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("factor > 0", name="ck_uom_conversions_factor_positive"),
        sa.CheckConstraint("from_uom <> to_uom", name="ck_uom_conversions_distinct_units"),
    )
    op.create_index("uq_uom_conversions_rule", "uom_conversions",
                    [sa.text("coalesce(item_code, '')"), "from_uom", "to_uom"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_uom_conversions_rule", table_name="uom_conversions")
    op.drop_table("uom_conversions")
