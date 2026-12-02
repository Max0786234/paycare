"""Stage 5 — vendor identification: GSTIN exact → normalised name/alias exact → fuzzy fallback."""

from __future__ import annotations

from datetime import date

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


_RESULT_TEXT = {"CANCELLED": "is shown as cancelled on", "SUSPENDED": "is shown as suspended on",
                "NOT_FOUND": "was not found on"}


def gst_registration(vendor: VendorRecord, repo: Repository, policy: Policy, today: date) -> tuple[Check, str]:
    """Use the latest MANUAL GST-portal check recorded by Procurement. Returns (check, status) where
    status is the value stored on invoices.gst_registration_status. No API is called."""
    if not vendor.gstin:
        return mk(policy, "GST_REGISTRATION", "SKIP", "Vendor has no GSTIN in the master."), "NOT_VERIFIED"
    rec = repo.latest_gstin_verification(vendor.gstin)
    if rec is None:
        return (mk(policy, "GST_REGISTRATION", "SKIP",
                   "GST registration not verified: no check on the GST portal has been recorded for this vendor. "
                   "Procurement can verify it on the GST portal (Search Taxpayer)."), "NOT_VERIFIED")
    who = f"{rec.checked_by} on {rec.checked_at:%d %b %Y}"
    age = (today - rec.checked_at.date()).days
    evidence = {"result": rec.result, "legal_name_seen": rec.legal_name_seen, "checked_by": rec.checked_by,
                "checked_at": rec.checked_at.isoformat(), "age_days": age, "source": "GST portal, manual check"}
    if age > policy.gst_verification_max_age_days:
        return (mk(policy, "GST_REGISTRATION", "SKIP",
                   f"Last GST-portal check ({rec.result.lower().replace('_', ' ')}) was by {who}, {age} days ago — "
                   f"older than the {policy.gst_verification_max_age_days}-day limit, so it no longer counts. "
                   "Procurement should re-verify.", evidence=evidence), "NOT_VERIFIED")
    status = f"MANUAL_{rec.result}"
    if rec.result != "ACTIVE":
        return (mk(policy, "GST_REGISTRATION", "FAIL",
                   f"GSTIN {vendor.gstin} {_RESULT_TEXT[rec.result]} the GST portal (manual check by {who}). "
                   "Do not pay until the vendor's registration is resolved.", evidence=evidence), status)
    seen = normalize_name(rec.legal_name_seen)
    same = bool(seen) and (seen == vendor.normalized_name or seen in vendor.aliases or
                           fuzz.WRatio(seen, vendor.normalized_name) >= policy.vendor_fuzzy_threshold)
    if not same:
        return (mk(policy, "GST_REGISTRATION", "FAIL",
                   f"GSTIN is active on the GST portal, but the legal name recorded there "
                   f"('{rec.legal_name_seen or 'not recorded'}') does not match {vendor.legal_name} "
                   f"(manual check by {who}).", expected=vendor.legal_name, actual=rec.legal_name_seen,
                   evidence=evidence), status)
    return (mk(policy, "GST_REGISTRATION", "PASS",
               f"GST registration active and legal name matches — manually verified on the GST portal by {who}.",
               evidence=evidence), status)


def run(inv: CanonicalInvoice, repo: Repository, policy: Policy, today: date | None = None
        ) -> tuple[StageResult, VendorRecord | None]:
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
    reg_check, reg_status = gst_registration(vendor, repo, policy, today or date.today())
    checks.append(reg_check)
    return (stage("vendor", "Vendor identification", checks, f"{vendor.legal_name} ({vendor.code}).",
                  output={"vendor_code": vendor.code, "method": method, "status": vendor.status,
                          "gst_registration": reg_status}), vendor)
