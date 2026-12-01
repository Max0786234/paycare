"""Stage 5 — vendor identification: GSTIN exact → normalised name/alias exact → fuzzy fallback."""

from __future__ import annotations

from rapidfuzz import fuzz

from paycare.domain.canonical import CanonicalInvoice
from paycare.domain.gst import normalize_gstin, validate_gstin
from paycare.domain.normalize import normalize_name
from paycare.policy import Policy
from paycare.rules.common import mk, stage
from paycare.rules.repository import Repository
from paycare.rules.types import Check, StageResult, VendorRecord


def identify(inv: CanonicalInvoice, repo: Repository, policy: Policy) -> tuple[VendorRecord | None, str, dict]:
    vendors = repo.vendors()
    gstin = normalize_gstin(inv.vendor_gstin)
    if gstin:
        for v in vendors:
            if v.gstin and v.gstin == gstin:
                return v, "gstin", {"gstin": gstin}
    name = normalize_name(inv.vendor_name)
    if name:
        for v in vendors:
            if name == v.normalized_name or name in v.aliases:
                return v, "name", {"normalized_name": name}
        best, best_score = None, 0.0
        for v in vendors:
            for candidate in (v.normalized_name, *v.aliases):
                score = fuzz.WRatio(name, candidate)
                if score > best_score:
                    best, best_score = v, score
        if best is not None and best_score >= policy.vendor_fuzzy_threshold:
            return best, "fuzzy", {"normalized_name": name, "score": round(best_score, 1)}
        return None, "none", {"normalized_name": name, "best_candidate": best.legal_name if best else None,
                              "best_score": round(best_score, 1)}
    return None, "none", {}


def run(inv: CanonicalInvoice, repo: Repository, policy: Policy) -> tuple[StageResult, VendorRecord | None]:
    checks: list[Check] = []
    vendor, method, ev = identify(inv, repo, policy)
    if vendor is None:
        checks.append(mk(policy, "VENDOR_UNKNOWN", "FAIL",
                         f"Vendor '{inv.vendor_name or 'unnamed'}' (GSTIN {inv.vendor_gstin or 'not printed'}) is not "
                         "in the vendor master. Procurement must onboard or identify the vendor.", evidence=ev))
        return stage("vendor", "Vendor identification", checks, "Vendor not identified."), None

    if method == "fuzzy":
        checks.append(mk(policy, "VENDOR_FUZZY_MATCH", "WARN",
                         f"Matched to {vendor.legal_name} by fuzzy name similarity ({ev['score']}).", evidence=ev))
    else:
        checks.append(mk(policy, "VENDOR_UNKNOWN", "PASS",
                         f"Identified {vendor.legal_name} ({vendor.code}) by {'GSTIN' if method == 'gstin' else 'name/alias'}.",
                         evidence=ev))

    if vendor.status == "blocked":
        checks.append(mk(policy, "VENDOR_BLOCKED", "FAIL",
                         f"{vendor.legal_name} is blocked in the vendor master; invoices from this vendor cannot proceed."))
    elif vendor.status == "inactive":
        checks.append(mk(policy, "VENDOR_INACTIVE", "FAIL", f"{vendor.legal_name} is marked inactive."))

    inv_gstin = normalize_gstin(inv.vendor_gstin)
    if inv_gstin is None:
        checks.append(mk(policy, "GSTIN_MATCHES_VENDOR_MASTER", "SKIP", "No GSTIN printed on the invoice."))
    elif inv_gstin == vendor.gstin:
        checks.append(mk(policy, "GSTIN_MATCHES_VENDOR_MASTER", "PASS", "Invoice GSTIN matches the vendor master record."))
    else:
        hint = "" if validate_gstin(inv_gstin).checksum_valid else " The printed GSTIN also fails the checksum (likely a typo)."
        checks.append(mk(policy, "GSTIN_MATCHES_VENDOR_MASTER", "FAIL",
                         f"Invoice GSTIN {inv_gstin} differs from the vendor master GSTIN {vendor.gstin}.{hint}",
                         expected=vendor.gstin, actual=inv_gstin))
    return (stage("vendor", "Vendor identification", checks, f"{vendor.legal_name} ({vendor.code}).",
                  output={"vendor_code": vendor.code, "method": method, "status": vendor.status}), vendor)
