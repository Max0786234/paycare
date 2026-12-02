from decimal import Decimal

import pytest
from pydantic import ValidationError

from paycare.policy import CHECK_CATALOG, DEFAULT_POLICY, Policy


def test_default_policy_is_valid_and_humans_authorise():
    assert "auto_authorise_below" not in DEFAULT_POLICY.model_dump()
    assert DEFAULT_POLICY.price_tolerance.pct == Decimal("1.0")
    assert DEFAULT_POLICY.approval_limits.admin is None  # segregation of duties


def test_legacy_stored_versions_with_null_auto_authorise_still_load():
    # Versions stored before 3 Dec 2026 carry the key; they are immutable, so loading must tolerate it.
    stored = {**DEFAULT_POLICY.model_dump(mode="json"), "auto_authorise_below": None}
    assert Policy.model_validate(stored) == DEFAULT_POLICY


def test_automatic_authorisation_cannot_be_switched_on():
    with pytest.raises(ValidationError, match="a person always authorises"):
        Policy.model_validate({"auto_authorise_below": "5000"})


def test_default_policy_roundtrips_through_json():
    assert Policy.model_validate(DEFAULT_POLICY.model_dump(mode="json")) == DEFAULT_POLICY


def test_severity_lookup_uses_override_then_default():
    p = Policy(severity_overrides={"DUPLICATE_SUSPECTED": "block"})
    assert p.severity("DUPLICATE_SUSPECTED") == "block"
    assert p.severity("VENDOR_BLOCKED") == "block"
    with pytest.raises(KeyError):
        p.severity("NOT_A_CHECK")


@pytest.mark.parametrize("code", ["CRITICAL_FIELD_UNVERIFIED", "QTY_EXCEEDS_AVAILABLE", "GSTIN_CHECKSUM"])
def test_safety_critical_checks_cannot_be_downgraded_to_info(code):
    with pytest.raises(ValidationError, match="minimum allowed"):
        Policy(severity_overrides={code: "info"})


def test_blocked_vendor_cannot_be_softened():
    with pytest.raises(ValidationError):
        Policy(severity_overrides={"VENDOR_BLOCKED": "review"})


def test_unknown_override_code_rejected():
    with pytest.raises(ValidationError, match="Unknown check code"):
        Policy(severity_overrides={"MADE_UP": "info"})


def test_unknown_policy_keys_rejected():
    with pytest.raises(ValidationError):
        Policy.model_validate({"price_tolerance": {"pct": 1}, "surprise": True})


def test_arithmetic_consistency_is_registered_as_consistency_not_proof():
    assert "not proof" in CHECK_CATALOG["INTERNALLY_CONSISTENT"].description
