"""Offline GSTIN validation.

IMPORTANT: these checks prove only that a GSTIN is *well-formed* (structure + check
character). They do NOT prove the GSTIN is registered, active, or belongs to the vendor.
No authoritative registry is consulted anywhere in PayCare (docs/01-ARCHITECTURE.md §6).

GSTIN layout (15 chars): SS PPPPPPPPPP E Z C
  SS  state code (2 digits)          PPPPPPPPPP  PAN of the taxpayer
  E   entity number for that PAN     Z           default 'Z'
  C   check character (mod-36, alternating weights 1,2)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman & Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}


def check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = CHARSET.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return CHARSET[(36 - total % 36) % 36]


def make_gstin(state_code: str, pan: str, entity: str = "1") -> str:
    """Build a GSTIN with a correct check character (used for synthetic data)."""
    body = f"{state_code}{pan}{entity}Z"
    if len(body) != 14:
        raise ValueError(f"bad GSTIN body {body!r}")
    return body + check_char(body)


def normalize_gstin(raw: str | None) -> str | None:
    if raw is None:
        return None
    s = re.sub(r"[\s\-./]", "", raw).upper()
    return s or None


@dataclass(frozen=True)
class GstinCheck:
    value: str | None
    format_valid: bool
    checksum_valid: bool
    state_code: str | None
    state_name: str | None
    message: str


def validate_gstin(raw: str | None) -> GstinCheck:
    g = normalize_gstin(raw)
    if not g:
        return GstinCheck(None, False, False, None, None, "GSTIN not present")
    if not GSTIN_RE.match(g):
        return GstinCheck(g, False, False, None, None, "GSTIN structure invalid (offline check)")
    state = g[:2]
    state_name = STATE_CODES.get(state)
    if state_name is None:
        return GstinCheck(g, False, False, state, None, f"Unknown GST state code {state} (offline check)")
    ok = check_char(g[:14]) == g[14]
    msg = ("GSTIN format and checksum valid (offline check; registration not verified)" if ok
           else "GSTIN check character does not match (offline check) — likely a typo or altered number")
    return GstinCheck(g, True, ok, state, state_name, msg)
