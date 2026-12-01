"""Integrity triggers (immutability, reservation transitions) + po_line_position view.

These rules are enforced by the database so that no code path (bug, script, future feature)
can silently rewrite processing history. See docs/01-ARCHITECTURE.md §5 and §7.

Note: TRUNCATE does not fire row triggers. The Admin-only "Reset demo environment" relies on
that deliberately and is logged in environment_resets (never truncated).

Revision ID: 0002
Revises: 0001
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

APPEND_ONLY_TABLES = (
    "invoice_lines",
    "extractions",
    "field_evidence",
    "line_matches",
    "check_results",
    "field_corrections",
    "approvals",
    "review_comments",
    "audit_log",
    "environment_resets",
)


def upgrade() -> None:
    # --- generic append-only guard -----------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION paycare_forbid_modification() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'paycare: table "%" is append-only (% rejected)', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END $$;
        """
    )
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_append_only
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION paycare_forbid_modification();
            """
        )

    # --- processing_runs: mutable only while queued/running ---------------------------
    op.execute(
        """
        CREATE FUNCTION paycare_guard_run() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'paycare: processing runs cannot be deleted'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.status IN ('completed', 'failed', 'interrupted') THEN
                RAISE EXCEPTION 'paycare: run % is % and immutable', OLD.id, OLD.status
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.invoice_id <> OLD.invoice_id OR NEW.run_no <> OLD.run_no
               OR NEW.policy_version_id <> OLD.policy_version_id OR NEW.trigger <> OLD.trigger THEN
                RAISE EXCEPTION 'paycare: run identity columns are immutable'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_processing_runs_guard
        BEFORE UPDATE OR DELETE ON processing_runs
        FOR EACH ROW EXECUTE FUNCTION paycare_guard_run();
        """
    )

    # --- processing_steps: a 'running' placeholder may transition exactly once --------
    op.execute(
        """
        CREATE FUNCTION paycare_guard_step() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'paycare: processing steps cannot be deleted'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.status <> 'running' THEN
                RAISE EXCEPTION 'paycare: step % is % and immutable', OLD.id, OLD.status
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.run_id <> OLD.run_id OR NEW.seq <> OLD.seq OR NEW.stage_key <> OLD.stage_key THEN
                RAISE EXCEPTION 'paycare: step identity columns are immutable'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_processing_steps_guard
        BEFORE UPDATE OR DELETE ON processing_steps
        FOR EACH ROW EXECUTE FUNCTION paycare_guard_step();
        """
    )

    # --- reservations: only RESERVED -> CONSUMED | RELEASED ---------------------------
    op.execute(
        """
        CREATE FUNCTION paycare_guard_reservation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'paycare: reservations cannot be deleted'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.state <> 'RESERVED' OR NEW.state NOT IN ('CONSUMED', 'RELEASED') THEN
                RAISE EXCEPTION 'paycare: illegal reservation transition % -> %', OLD.state, NEW.state
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.po_line_id <> OLD.po_line_id OR NEW.invoice_id <> OLD.invoice_id
               OR NEW.invoice_line_id <> OLD.invoice_line_id OR NEW.run_id <> OLD.run_id
               OR NEW.qty <> OLD.qty OR NEW.amount <> OLD.amount THEN
                RAISE EXCEPTION 'paycare: reservation quantities and references are immutable'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            NEW.closed_at := COALESCE(NEW.closed_at, now());
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_po_line_reservations_guard
        BEFORE UPDATE OR DELETE ON po_line_reservations
        FOR EACH ROW EXECUTE FUNCTION paycare_guard_reservation();
        """
    )

    # --- policy_versions: config immutable; only activation flag may change ----------
    op.execute(
        """
        CREATE FUNCTION paycare_guard_policy() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'paycare: policy versions cannot be deleted'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.config IS DISTINCT FROM OLD.config OR NEW.version <> OLD.version THEN
                RAISE EXCEPTION 'paycare: policy version % is immutable; create a new version', OLD.version
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_policy_versions_guard
        BEFORE UPDATE OR DELETE ON policy_versions
        FOR EACH ROW EXECUTE FUNCTION paycare_guard_policy();
        """
    )

    # --- PO line position view (docs §5.2) --------------------------------------------
    op.execute(
        """
        CREATE VIEW po_line_position AS
        WITH rcv AS (
            SELECT po_line_id, SUM(qty_received - qty_rejected) AS qty
            FROM grn_lines GROUP BY po_line_id
        ), res AS (
            SELECT po_line_id,
                   SUM(qty) FILTER (WHERE state = 'CONSUMED') AS consumed,
                   SUM(qty) FILTER (WHERE state = 'RESERVED') AS reserved
            FROM po_line_reservations GROUP BY po_line_id
        )
        SELECT pl.id                                         AS po_line_id,
               pl.po_id,
               pl.line_no,
               COALESCE(pl.requires_grn, po.requires_grn)    AS requires_grn,
               pl.qty_ordered,
               COALESCE(rcv.qty, 0)                          AS qty_received,
               COALESCE(res.consumed, 0)                     AS qty_consumed,
               COALESCE(res.reserved, 0)                     AS qty_reserved,
               (CASE WHEN COALESCE(pl.requires_grn, po.requires_grn)
                     THEN COALESCE(rcv.qty, 0) ELSE pl.qty_ordered END)
                 - COALESCE(res.consumed, 0) - COALESCE(res.reserved, 0) AS qty_available
        FROM po_lines pl
        JOIN purchase_orders po ON po.id = pl.po_id
        LEFT JOIN rcv ON rcv.po_line_id = pl.id
        LEFT JOIN res ON res.po_line_id = pl.id;
        """
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS po_line_position")
    op.execute("DROP TRIGGER IF EXISTS trg_policy_versions_guard ON policy_versions")
    op.execute("DROP TRIGGER IF EXISTS trg_po_line_reservations_guard ON po_line_reservations")
    op.execute("DROP TRIGGER IF EXISTS trg_processing_steps_guard ON processing_steps")
    op.execute("DROP TRIGGER IF EXISTS trg_processing_runs_guard ON processing_runs")
    for table in APPEND_ONLY_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}")
    for fn in (
        "paycare_guard_policy",
        "paycare_guard_reservation",
        "paycare_guard_step",
        "paycare_guard_run",
        "paycare_forbid_modification",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}()")
