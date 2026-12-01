"""Scenario manifest: ordered, reproducible demo/test steps (docs/01-ARCHITECTURE.md §7).

Each scenario uses its own POs, so scenarios are independent of each other. Re-running a
scenario requires "Reset demo environment" first (otherwise the second submission is correctly
detected as an exact-file duplicate).
"""

from __future__ import annotations


def submit(inv_id: str) -> dict:
    return {"action": "submit", "invoice": inv_id}


def approve(inv_id: str, role: str, comment: str) -> dict:
    return {"action": "approve", "invoice": inv_id, "role": role, "comment": comment}


def reject(inv_id: str, role: str, comment: str) -> dict:
    return {"action": "reject", "invoice": inv_id, "role": role, "comment": comment}


SCENARIOS: list[dict] = [
    {
        "key": "happy", "title": "Happy path — clean invoice to authorisation",
        "story": "A clean digital invoice that matches PO-2026-0101 and its goods receipt exactly. "
                 "All checks pass; it is routed to the Finance Manager because it exceeds the AP limit.",
        "steps": [submit("H1"), approve("H1", "finance_manager", "Matches PO and GRN.")],
    },
    {
        "key": "edge1_split", "title": "Edge case 1 — split invoices over-bill cumulatively",
        "story": "PO for 10 laptops received in two deliveries (6 + 4). The first invoice (6) is approved. "
                 "The second bills 5 although only 4 received units remain → review. After rejection, "
                 "the vendor's corrected re-bill for 4 passes.",
        "steps": [
            submit("E1a"), approve("E1a", "finance_manager", "First delivery, matches GRN-2026-0202."),
            submit("E1b"),
            reject("E1b", "ap_executive", "Over-billed by 1 unit across invoices; requested revised invoice."),
            submit("E1c"),
        ],
    },
    {
        "key": "edge2_scanned", "title": "Edge case 2 — poor scans: implied PO and missing total",
        "story": "A poor-quality scan with no PO number ('your order dated 14-Oct'): PayCare infers the PO "
                 "from the vendor's open POs and line items, and asks a human to confirm. A second scan "
                 "has no readable total: critical field missing → review, never guessed.",
        "steps": [submit("E2a"), submit("E2b")],
    },
    {
        "key": "edge3_duplicate", "title": "Edge case 3 — near-duplicate resubmission",
        "story": "The original invoice is approved. The vendor re-sends it from another template, scanned, "
                 "with the number formatted INV/2026/42 → blocked as a duplicate of the original. A third "
                 "invoice with a new number but identical amount two days later is flagged as suspected.",
        "steps": [submit("E3a"), approve("E3a", "finance_manager", "Matches PO and GRN."),
                  submit("E3b"), submit("E3c")],
    },
    {
        "key": "edge4_tolerance_gst", "title": "Edge case 4 — price tolerance, live policy change, GST type",
        "story": "Monitors billed 3% over the PO price exceed the 1% / INR 500 tolerance → review. An admin "
                 "raises the tolerance (new policy version) and reprocesses: a new run is created and passes, "
                 "while run 1 stays on record. Separately, an intra-state vendor charging IGST is flagged.",
        "steps": [
            submit("E4a"),
            {"action": "policy_change", "role": "admin",
             "changes": {"price_tolerance": {"pct": "3.5", "abs": "1000"}},
             "note": "Negotiated price revision window for Q4"},
            {"action": "reprocess", "invoice": "E4a", "expect_outcome": "APPROVED_FOR_AUTHORISATION"},
            {"action": "policy_restore", "role": "admin", "note": "Restore baseline tolerance"},
            submit("E4b"),
        ],
    },
    {
        "key": "coverage", "title": "Coverage set — additional rules",
        "story": "Independent invoices exercising blocked/unknown vendors, arithmetic errors, two-way "
                 "services matching, tax-inclusive pricing, closed POs, missing GRNs, GSTIN typos, "
                 "unmatched lines and a clean scan.",
        "steps": [submit(f"X{i}") for i in range(1, 11)],
    },
]
