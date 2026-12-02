"""Deterministic synthetic procurement world for ABC Technologies Pvt. Ltd.

All companies, people and GSTINs are fictional. GSTINs carry valid check characters so the
offline checksum check passes; they are NOT real registrations. GST rates are synthetic and
come from PO lines; PayCare is not a tax-rate authority.

The world has two parts:
- SCENARIO_POS: hand-crafted POs/GRNs that the demo and test invoices refer to.
- background POs: generated with a fixed seed for realistic volume (and as distractors).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from paycare.domain.gst import make_gstin
from paycare.domain.money import D, q2

SEED_VERSION = "2026.12-v1"
RNG_SEED = 20261201

COMPANY = {
    "legal_name": "ABC Technologies Pvt. Ltd.",
    "state_code": "29",
    "address": "4th Floor, Prestige Tech Park, Outer Ring Road, Marathahalli, Bengaluru, Karnataka 560103",
    "pan": "AABCA4821K",
}
COMPANY["gstin"] = make_gstin(COMPANY["state_code"], COMPANY["pan"])

# Unit-of-measure conversions (master data): 1 from_uom = factor x to_uom. item_code None = all items.
# Units are stored normalised (see rules/matching.norm_uom). Only these are applied; anything else
# billed in a different unit is flagged UOM_MISMATCH for a person to resolve.
UOM_CONVERSIONS = [
    {"item_code": "PPR-A4", "from_uom": "BOX", "to_uom": "REAM", "factor": D("5"),
     "note": "Supplier carton of A4 copier paper = 5 reams of 500 sheets"},
    {"item_code": "PEN-BLU", "from_uom": "EA", "to_uom": "BOX", "factor": D("0.02"),
     "note": "Ball pens are ordered in boxes of 50; 1 pen = 1/50 box"},
    {"item_code": None, "from_uom": "DOZ", "to_uom": "EA", "factor": D("12"), "note": "1 dozen = 12 each"},
]

USERS = [
    {"name": "Priya Nair", "email": "priya.nair@abctech.example", "role": "ap_executive"},
    {"name": "Rahul Mehta", "email": "rahul.mehta@abctech.example", "role": "procurement"},
    {"name": "Anita Desai", "email": "anita.desai@abctech.example", "role": "finance_manager"},
    {"name": "Vikram Rao", "email": "vikram.rao@abctech.example", "role": "admin"},
]


@dataclass(frozen=True)
class VendorSpec:
    code: str
    legal_name: str
    state_code: str
    city: str
    entity: str  # PAN 4th char: C company, F firm/LLP, P proprietor
    category: str
    status: str = "active"
    aliases: tuple[str, ...] = ()
    terms: int = 30


VENDORS: list[VendorSpec] = [
    VendorSpec("V001", "TechWorld Pvt. Ltd.", "29", "Bengaluru", "C", "it_hardware",
               aliases=("TechWorld", "Tech World Pvt Ltd")),
    VendorSpec("V002", "Northstar IT Solutions Pvt. Ltd.", "07", "New Delhi", "C", "it_hardware",
               aliases=("Northstar IT",)),
    VendorSpec("V003", "Sharma Office Supplies", "29", "Bengaluru", "P", "furniture",
               aliases=("Sharma Stationers & Furniture",)),
    VendorSpec("V004", "Mumbai Peripherals LLP", "27", "Mumbai", "F", "it_hardware"),
    VendorSpec("V005", "Chennai Cables & Wires Pvt. Ltd.", "33", "Chennai", "C", "networking"),
    VendorSpec("V006", "Bangalore Digital Systems Pvt. Ltd.", "29", "Bengaluru", "C", "it_hardware",
               aliases=("BDS", "Bangalore Digital")),
    VendorSpec("V007", "Kaveri Facility Services Pvt. Ltd.", "29", "Bengaluru", "C", "svc_housekeeping"),
    VendorSpec("V008", "CloudNest Software Pvt. Ltd.", "29", "Bengaluru", "C", "svc_software"),
    VendorSpec("V009", "Deccan Networks Pvt. Ltd.", "36", "Hyderabad", "C", "networking"),
    VendorSpec("V010", "Pune Furniture Works", "27", "Pune", "F", "furniture"),
    VendorSpec("V011", "Ganga Print Solutions", "09", "Noida", "F", "stationery"),
    VendorSpec("V012", "Coastal Electricals Pvt. Ltd.", "32", "Kochi", "C", "electrical", status="inactive"),
    VendorSpec("V013", "Swift Logistics India Pvt. Ltd.", "06", "Gurugram", "C", "svc_logistics"),
    VendorSpec("V014", "Orbit Security Systems", "24", "Ahmedabad", "F", "security"),
    VendorSpec("V015", "Nilgiri Pantry Supplies", "33", "Coimbatore", "P", "pantry"),
    VendorSpec("V016", "Apex Power Solutions Pvt. Ltd.", "29", "Bengaluru", "C", "electrical"),
    VendorSpec("V017", "Silverline Stationery Mart", "29", "Bengaluru", "P", "stationery"),
    VendorSpec("V018", "Vertex Data Centre Services Pvt. Ltd.", "27", "Navi Mumbai", "C", "svc_colo"),
    VendorSpec("V019", "Greenleaf Housekeeping Co.", "29", "Bengaluru", "F", "svc_housekeeping"),
    VendorSpec("V020", "Prime Gadgets Trading Co.", "19", "Kolkata", "F", "it_hardware", status="blocked"),
    VendorSpec("V021", "Horizon Office Interiors", "29", "Bengaluru", "F", "furniture"),
    VendorSpec("V022", "Matrix Printers & Copiers", "29", "Bengaluru", "F", "svc_amc"),
    VendorSpec("V023", "BlueRiver Water Solutions", "29", "Bengaluru", "P", "pantry"),
    VendorSpec("V024", "Trident Telecom Services Pvt. Ltd.", "07", "New Delhi", "C", "svc_colo",
               status="inactive"),
    VendorSpec("V025", "Zenith Training Academy", "29", "Bengaluru", "F", "svc_training"),
]

# Vendor that is *not* in the master (used by the unknown-vendor test invoice).
UNKNOWN_VENDOR = VendorSpec("X999", "Quickfix Hardware Traders", "29", "Bengaluru", "P", "it_hardware")


@dataclass(frozen=True)
class Item:
    code: str
    description: str
    hsn_sac: str
    uom: str
    price: Decimal
    rate: Decimal
    service: bool = False


def _i(code, desc, hsn, uom, price, rate="18", service=False) -> Item:
    return Item(code, desc, hsn, uom, D(price), D(rate), service)


ITEMS: dict[str, Item] = {i.code: i for i in [
    _i("LAP-5440", "Dell Latitude 5440 Laptop (i5, 16GB RAM, 512GB SSD)", "8471", "EA", "50000"),
    _i("LAP-T14", "Lenovo ThinkPad T14 Gen 4 Laptop (i7, 16GB, 512GB)", "8471", "EA", "62000"),
    _i("DOCK-WD19", "Dell WD19S USB-C Docking Station", "8471", "EA", "8500"),
    _i("MON-24", "Dell P2423 24-inch IPS Monitor", "8528", "EA", "12000"),
    _i("MON-27", "LG 27UP850 27-inch 4K Monitor", "8528", "EA", "21000"),
    _i("KB-MK270", "Logitech MK270 Wireless Keyboard & Mouse Combo", "8471", "EA", "1650"),
    _i("HS-H390", "Logitech H390 USB Headset", "8518", "EA", "2100"),
    _i("SW-24P", "Cisco CBS250 24-Port Gigabit Managed Switch", "8517", "EA", "28500"),
    _i("CAB-C6", "Cat6 UTP Cable Box (305 m)", "8544", "BOX", "9800"),
    _i("PATCH-1M", "Cat6 Patch Cord 1 m", "8544", "EA", "120"),
    _i("CHR-ERG", "Ergonomic Office Chair (mesh back, adjustable)", "9401", "EA", "9500"),
    _i("DSK-1460", "Office Desk 1400 x 600 mm (laminated)", "9403", "EA", "14200"),
    _i("CAB-STL", "Steel Filing Cabinet, 4 Drawer", "9403", "EA", "11800"),
    _i("PPR-A4", "A4 Copier Paper 75 GSM (ream of 500)", "4802", "REAM", "260"),
    _i("PEN-BLU", "Ball Pens Blue (box of 50)", "9608", "BOX", "250"),
    _i("TNR-26A", "HP 26A Black Toner Cartridge", "8443", "EA", "6900"),
    _i("WTR-20L", "Packaged Drinking Water 20 L Jar", "2201", "EA", "90", rate="5"),
    _i("UPS-3K", "APC 3 kVA Online UPS", "8504", "EA", "72000"),
    _i("AC-15T", "Split Air Conditioner 1.5 Ton, 5 Star", "8415", "EA", "38000"),
    _i("CCTV-DOME", "4MP IP Dome Camera", "8525", "EA", "4800"),
    _i("NVR-16", "16-Channel Network Video Recorder", "8521", "EA", "18500"),
    _i("SVC-HK", "Housekeeping services — monthly contract", "998533", "MON", "85000", service=True),
    _i("SVC-M365", "Microsoft 365 Business Standard licence (annual, per user)", "997331", "EA", "9400",
       service=True),
    _i("SVC-AMC", "Annual maintenance contract — printers & copiers", "998713", "EA", "36000", service=True),
    _i("SVC-COLO", "Colocation rack rental — monthly", "998315", "MON", "65000", service=True),
    _i("SVC-TRN", "Instructor-led training workshop (per day)", "999293", "DAY", "45000", service=True),
    _i("SVC-LOG", "Freight & logistics — per shipment", "996511", "EA", "15000", service=True),
]}

CATEGORY_ITEMS: dict[str, list[str]] = {
    "it_hardware": ["LAP-5440", "LAP-T14", "DOCK-WD19", "MON-24", "MON-27", "KB-MK270", "HS-H390"],
    "networking": ["SW-24P", "CAB-C6", "PATCH-1M"],
    "furniture": ["CHR-ERG", "DSK-1460", "CAB-STL"],
    "stationery": ["PPR-A4", "PEN-BLU", "TNR-26A"],
    "electrical": ["UPS-3K", "AC-15T"],
    "security": ["CCTV-DOME", "NVR-16"],
    "pantry": ["WTR-20L"],
    "svc_housekeeping": ["SVC-HK"],
    "svc_software": ["SVC-M365"],
    "svc_logistics": ["SVC-LOG"],
    "svc_colo": ["SVC-COLO"],
    "svc_amc": ["SVC-AMC"],
    "svc_training": ["SVC-TRN"],
}


@dataclass
class POLineSpec:
    line_no: int
    item_code: str
    qty: Decimal
    unit_price: Decimal

    @property
    def item(self) -> Item:
        return ITEMS[self.item_code]


@dataclass
class GRNSpec:
    grn_number: str
    received_date: date
    qty_by_line: dict[int, Decimal]  # line_no -> qty received
    rejected_by_line: dict[int, Decimal] = field(default_factory=dict)


@dataclass
class POSpec:
    po_number: str
    vendor_code: str
    po_date: date
    lines: list[POLineSpec]
    requires_grn: bool = True
    status: str = "open"
    grns: list[GRNSpec] = field(default_factory=list)
    notes: str | None = None
    scenario: str | None = None

    def totals(self) -> tuple[Decimal, Decimal, Decimal]:
        sub = sum((q2(ln.qty * ln.unit_price) for ln in self.lines), Decimal("0"))
        tax = sum((q2(ln.qty * ln.unit_price * ln.item.rate / 100) for ln in self.lines), Decimal("0"))
        return sub, tax, sub + tax


def _po(number, vendor, d, lines, grns=(), requires_grn=True, status="open", scenario=None, notes=None):
    return POSpec(
        po_number=number, vendor_code=vendor, po_date=d,
        lines=[POLineSpec(i + 1, code, D(qty), D(price) if price is not None else ITEMS[code].price)
               for i, (code, qty, price) in enumerate(lines)],
        requires_grn=requires_grn, status=status,
        grns=[GRNSpec(n, gd, {k: D(v) for k, v in q.items()}) for n, gd, q in grns],
        scenario=scenario, notes=notes,
    )


Y = 2026
SCENARIO_POS: list[POSpec] = [
    _po("PO-2026-0101", "V001", date(Y, 10, 6), [("LAP-5440", 10, None), ("DOCK-WD19", 10, None)],
        [("GRN-2026-0201", date(Y, 10, 20), {1: 10, 2: 10})], scenario="happy"),
    _po("PO-2026-0102", "V002", date(Y, 10, 3), [("LAP-T14", 10, None)],
        [("GRN-2026-0202", date(Y, 10, 18), {1: 6}), ("GRN-2026-0203", date(Y, 10, 28), {1: 4})],
        scenario="edge1_split"),
    _po("PO-2026-0103", "V003", date(Y, 10, 14), [("CHR-ERG", 12, None), ("DSK-1460", 6, None)],
        [("GRN-2026-0204", date(Y, 10, 27), {1: 12, 2: 6})], scenario="edge2_scanned"),
    _po("PO-2026-0111", "V003", date(Y, 10, 9), [("PPR-A4", 200, None), ("PEN-BLU", 20, None)],
        [("GRN-2026-0211", date(Y, 10, 16), {1: 200, 2: 20})], scenario="edge2_scanned",
        notes="Distractor: another open PO for the same vendor"),
    _po("PO-2026-0112", "V003", date(Y, 10, 21), [("CAB-STL", 4, None)],
        [("GRN-2026-0212", date(Y, 11, 2), {1: 4})], scenario="edge2_scanned",
        notes="Distractor: another open PO for the same vendor"),
    _po("PO-2026-0104", "V004", date(Y, 10, 8),
        [("MON-27", 8, None), ("KB-MK270", 20, None), ("HS-H390", 20, None)],
        [("GRN-2026-0205", date(Y, 10, 24), {1: 8, 2: 20, 3: 20})], scenario="edge3_duplicate"),
    _po("PO-2026-0105", "V005", date(Y, 10, 5), [("MON-24", 20, None), ("CAB-C6", 5, None)],
        [("GRN-2026-0206", date(Y, 10, 22), {1: 20, 2: 5})], scenario="edge4_tolerance"),
    _po("PO-2026-0106", "V006", date(Y, 10, 12), [("LAP-5440", 5, None), ("MON-24", 5, None)],
        [("GRN-2026-0207", date(Y, 10, 26), {1: 5, 2: 5})], scenario="edge4_gst"),
    _po("PO-2026-0107", "V007", date(Y, 9, 25), [("SVC-HK", 3, None)], requires_grn=False,
        scenario="edge2_scanned", notes="Housekeeping Oct–Dec 2026"),
    _po("PO-2026-0108", "V008", date(Y, 10, 1), [("SVC-M365", 8, None)], requires_grn=False,
        scenario="coverage"),
    _po("PO-2026-0109", "V020", date(Y, 9, 15), [("KB-MK270", 10, None)],
        [("GRN-2026-0208", date(Y, 9, 30), {1: 10})], scenario="coverage"),
    _po("PO-2026-0110", "V009", date(Y, 8, 20), [("SW-24P", 4, None), ("PATCH-1M", 100, None)],
        [("GRN-2026-0209", date(Y, 9, 2), {1: 4, 2: 100})], status="closed", scenario="coverage"),
    _po("PO-2026-0113", "V016", date(Y, 10, 30), [("UPS-3K", 2, None)], scenario="coverage",
        notes="Goods not yet received"),
    _po("PO-2026-0114", "V017", date(Y, 10, 10), [("PPR-A4", 100, None), ("TNR-26A", 6, None)],
        [("GRN-2026-0213", date(Y, 10, 17), {1: 100, 2: 6})], scenario="coverage"),
    _po("PO-2026-0115", "V010", date(Y, 10, 2), [("DSK-1460", 10, None), ("CHR-ERG", 10, None)],
        [("GRN-2026-0214", date(Y, 10, 25), {1: 10, 2: 10})], scenario="coverage"),
    _po("PO-2026-0116", "V014", date(Y, 10, 7), [("CCTV-DOME", 16, None), ("NVR-16", 1, None)],
        [("GRN-2026-0215", date(Y, 10, 29), {1: 16, 2: 1})], scenario="coverage"),
    _po("PO-2026-0117", "V022", date(Y, 10, 4), [("SVC-AMC", 1, None), ("TNR-26A", 4, None)],
        [("GRN-2026-0216", date(Y, 10, 15), {2: 4})], scenario="coverage",
        notes="AMC is a service line; toner is received"),
    _po("PO-2026-0118", "V021", date(Y, 10, 11), [("CAB-STL", 6, None)],
        [("GRN-2026-0217", date(Y, 10, 30), {1: 6})], scenario="coverage"),
]

# Scenario vendors whose PO landscape must stay exactly as designed (PO inference relies on it).
_EXCLUDED_FROM_BACKGROUND = {"V003", "V020"}


def _pan(rng: random.Random, spec: VendorSpec) -> str:
    letters = "ABCDEFGHJKLMNPRSTUVWXYZ"
    first_letter = spec.legal_name[0].upper()
    return (
        "".join(rng.choice(letters) for _ in range(3)) + spec.entity + first_letter
        + f"{rng.randrange(1000, 9999)}" + rng.choice(letters)
    )


def vendor_gstins() -> dict[str, str]:
    rng = random.Random(RNG_SEED)
    out = {}
    for spec in VENDORS + [UNKNOWN_VENDOR]:
        out[spec.code] = make_gstin(spec.state_code, _pan(rng, spec))
    return out


def background_pos(count: int = 45) -> list[POSpec]:
    rng = random.Random(RNG_SEED + 1)
    eligible = [v for v in VENDORS if v.code not in _EXCLUDED_FROM_BACKGROUND]
    pos: list[POSpec] = []
    grn_seq = 1
    for n in range(1, count + 1):
        vendor = rng.choice(eligible)
        pool = CATEGORY_ITEMS[vendor.category]
        k = min(len(pool), rng.randint(1, 4))
        codes = rng.sample(pool, k)
        po_date = date(Y, 8, 1) + timedelta(days=rng.randint(0, 80))
        service = all(ITEMS[c].service for c in codes)
        lines = []
        for i, code in enumerate(codes, start=1):
            item = ITEMS[code]
            qty = D(rng.choice([1, 2, 3]) if item.service else rng.choice([2, 4, 5, 6, 8, 10, 12, 20, 25, 50]))
            if item.uom in ("REAM", "EA") and item.price < 500 and not item.service:
                qty = qty * 10
            factor = D(rng.choice(["0.96", "0.98", "1.00", "1.00", "1.02"]))
            price = (item.price * factor / 10).quantize(D("1")) * 10
            lines.append(POLineSpec(i, code, qty, price))
        status = rng.choices(["open", "closed", "cancelled"], weights=[80, 15, 5])[0]
        if vendor.status != "active":
            status = "closed"
        po = POSpec(f"PO-2026-{n:04d}", vendor.code, po_date, lines, requires_grn=not service,
                    status=status, scenario=None)
        if po.requires_grn and status != "cancelled":
            mode = "full" if status == "closed" else rng.choices(
                ["full", "split", "partial", "none"], weights=[70, 15, 10, 5])[0]
            recv_date = po_date + timedelta(days=rng.randint(7, 20))
            if mode == "full":
                po.grns.append(GRNSpec(f"GRN-2026-{grn_seq:04d}", recv_date, {ln.line_no: ln.qty for ln in lines}))
                grn_seq += 1
            elif mode == "split":
                first = {ln.line_no: (ln.qty / 2).quantize(D("1")) for ln in lines}
                second = {ln.line_no: ln.qty - first[ln.line_no] for ln in lines}
                po.grns.append(GRNSpec(f"GRN-2026-{grn_seq:04d}", recv_date, first))
                po.grns.append(GRNSpec(f"GRN-2026-{grn_seq + 1:04d}", recv_date + timedelta(days=9), second))
                grn_seq += 2
            elif mode == "partial":
                part = {ln.line_no: max(D(1), (ln.qty * D(rng.choice(["0.5", "0.6", "0.8"]))).quantize(D("1")))
                        for ln in lines}
                po.grns.append(GRNSpec(f"GRN-2026-{grn_seq:04d}", recv_date, part))
                grn_seq += 1
        pos.append(po)
    return pos


def all_pos() -> list[POSpec]:
    return background_pos() + SCENARIO_POS


def vendor_by_code() -> dict[str, VendorSpec]:
    return {v.code: v for v in VENDORS + [UNKNOWN_VENDOR]}
