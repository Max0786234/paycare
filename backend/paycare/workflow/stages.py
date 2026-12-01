PIPELINE_STAGES: list[tuple[str, str]] = [
    ("intake", "Intake"),
    ("document", "Document analysis"),
    ("extraction", "Extraction"),
    ("evidence", "Evidence verification"),
    ("vendor", "Vendor identification"),
    ("po", "PO discovery"),
    ("lines", "Line matching"),
    ("receipt", "Receipt check (GRN)"),
    ("tax_duplicates", "Tax, arithmetic & duplicates"),
    ("decision", "Decision"),
]
STAGE_LABELS = dict(PIPELINE_STAGES)
STAGE_SEQ = {k: i + 1 for i, (k, _) in enumerate(PIPELINE_STAGES)}

OUTCOME_TO_STATUS = {"APPROVED_FOR_AUTHORISATION": "AWAITING_AUTHORISATION",
                     "REVIEW_REQUIRED": "NEEDS_REVIEW", "BLOCKED": "BLOCKED"}
TERMINAL_INVOICE_STATUSES = {"APPROVED", "REJECTED", "VOIDED"}
