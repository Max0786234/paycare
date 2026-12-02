"""Manual GST-portal verifications (append-only) + wider invoice GST registration status.

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gstin_verifications",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("vendor_id", sa.BigInteger(), sa.ForeignKey("vendors.id"), nullable=False),
        sa.Column("gstin", sa.String(15), nullable=False),
        sa.Column("result", sa.String(12), nullable=False),
        sa.Column("legal_name_seen", sa.String(200)),
        sa.Column("note", sa.Text()),
        sa.Column("source", sa.String(20), nullable=False, server_default="GST_PORTAL_MANUAL"),
        sa.Column("checked_by_user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("corrects_id", sa.BigInteger(), sa.ForeignKey("gstin_verifications.id")),
        sa.CheckConstraint("result IN ('ACTIVE', 'CANCELLED', 'SUSPENDED', 'NOT_FOUND')",
                           name="ck_gstin_verifications_result"),
        sa.CheckConstraint("source = 'GST_PORTAL_MANUAL'", name="ck_gstin_verifications_source"),
    )
    op.create_index("ix_gstin_verifications_vendor_id", "gstin_verifications", ["vendor_id"])
    op.create_index("ix_gstin_verifications_gstin_checked", "gstin_verifications", ["gstin", "checked_at"])
    op.execute(
        """
        CREATE TRIGGER trg_gstin_verifications_append_only
        BEFORE UPDATE OR DELETE ON gstin_verifications
        FOR EACH ROW EXECUTE FUNCTION paycare_forbid_modification();
        """
    )
    op.drop_constraint("ck_invoices_gst_reg_status", "invoices", type_="check")
    op.create_check_constraint(
        "ck_invoices_gst_reg_status", "invoices",
        "gst_registration_status IN ('NOT_VERIFIED', 'MANUAL_ACTIVE', 'MANUAL_CANCELLED', "
        "'MANUAL_SUSPENDED', 'MANUAL_NOT_FOUND')",
    )


def downgrade() -> None:
    op.execute("UPDATE invoices SET gst_registration_status = 'NOT_VERIFIED'")
    op.drop_constraint("ck_invoices_gst_reg_status", "invoices", type_="check")
    op.create_check_constraint("ck_invoices_gst_reg_status", "invoices",
                               "gst_registration_status IN ('NOT_VERIFIED')")
    op.execute("DROP TRIGGER IF EXISTS trg_gstin_verifications_append_only ON gstin_verifications")
    op.drop_index("ix_gstin_verifications_gstin_checked", table_name="gstin_verifications")
    op.drop_index("ix_gstin_verifications_vendor_id", table_name="gstin_verifications")
    op.drop_table("gstin_verifications")
