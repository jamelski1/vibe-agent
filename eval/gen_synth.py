"""Synthetic seed repositories for the evaluation suite. Standard library only.

Generates Harborline, a fictional back-office package for a small marina and port, at three sizes
from one seed. Same seed and size: byte-identical output. The code is real and runs: a shared core
(money, dates, ids, validation, text, a registry), one data class per area of work, and per area a
rules module, a service class, reports and, at larger sizes, exports, alerts, history and an audit.
Call chains run several modules deep and every area but the first prices part of its charge from
the area before it. The package ships with its own passing test suite.

Mess is planted deliberately and recorded in a manifest next to the repository:
    duplicates      copies of core helpers under new names in other modules (two identical, one
                    lightly edited), the kind `vibe duplicates` should find
    dead code       functions nothing calls, tests included, and one module nothing imports
    naming pocket   one area whose functions and methods are camelCase in a snake_case package

The manifest records every module, function, call edge and reference, and is checked against an
independent AST walk of the output before the generator returns; a wrong manifest is an error.

    python eval/gen_synth.py generate --size medium --out eval/cache/synth-medium
    python eval/gen_synth.py record            # generate every size and pin their tree hashes
    python eval/gen_synth.py verify            # regenerate and fail if any hash differs
    python eval/gen_synth.py tasks             # (re)derive the orientation tasks from the manifests
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import random
import re
import shutil
import string
import sys
import tempfile
from pathlib import Path

EVAL = Path(__file__).resolve().parent
PACKAGE = "harborline"
DOMAIN = "Harborline: the back office of a small marina and port (berths, moorings, vessels, crew, fuel, ...)"
DEFAULT_SEED = 7
SIZES = {"small": {"areas": 2, "modules_per_area": 3},
         "medium": {"areas": 9, "modules_per_area": 5},
         "large": {"areas": 24, "modules_per_area": 7}}
SLOTS = ("rules", "service", "reports", "exports", "alerts", "history", "audit")
TEST_CMD = ["python", "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-q"]
HASH_IGNORE = {".git", "__pycache__", ".vibe"}


class SynthError(Exception):
    """The generated repository and its manifest disagree, or a pin does not match."""


# ----------------------------------------------------------------------------- the domain

# name, Entity, variable, singular, plural, measure, unit, extra, rate constant, id prefix,
# (open, busy, closed) statuses, three demo names
POOL = [
    ("berths", "Berth", "berth", "berth", "berths", "length_m", "metre", "depth_m", "BERTH_RATE_PER_M", "BR",
     ("free", "occupied", "retired"), ("North Quay 1", "North Quay 2", "Fishermans Wharf 4")),
    ("moorings", "Mooring", "mooring", "mooring", "moorings", "chain_length_m", "metre", "swing_radius_m",
     "MOORING_RATE_PER_M", "MO", ("available", "taken", "condemned"), ("Swinging Mooring A1", "Trot 3 East", "Trot 3 West")),
    ("vessels", "Vessel", "vessel", "vessel", "vessels", "loa_m", "metre", "beam_m", "VESSEL_DUES_PER_M", "VS",
     ("registered", "alongside", "struck_off"), ("MV Saltmarsh", "Kittiwake II", "Grey Seal")),
    ("crew", "CrewMember", "member", "crew member", "crew members", "hours_logged", "hour", "rest_hours",
     "CREW_HOURLY_RATE", "CR", ("standby", "on_watch", "discharged"), ("A. Penrose", "D. Okafor", "M. Lindqvist")),
    ("fuel", "FuelLot", "lot", "fuel lot", "fuel lots", "litres", "litre", "density", "FUEL_PRICE_PER_LITRE", "FL",
     ("sealed", "dispensing", "drained"), ("Diesel tank 1", "Diesel tank 2", "Petrol bowser")),
    ("tides", "TideWindow", "window", "tide window", "tide windows", "height_m", "metre", "duration_min",
     "TIDE_GATE_FEE_PER_M", "TW", ("forecast", "open", "lapsed"), ("Morning springs", "Evening springs", "Neap slack")),
    ("maintenance", "WorkOrder", "order", "work order", "work orders", "labour_hours", "hour", "parts_cost",
     "MAINT_HOURLY_RATE", "WO", ("planned", "in_progress", "closed"), ("Pontoon C decking", "Fuel pump seal", "Crane inspection")),
    ("ledger", "LedgerEntry", "entry", "ledger entry", "ledger entries", "amount_units", "unit", "tax_pct",
     "LEDGER_FEE_PER_UNIT", "LE", ("draft", "posted", "voided"), ("Quarterly dues", "Crane hire", "Water and power")),
    ("permits", "Permit", "permit", "permit", "permits", "days_valid", "day", "holders", "PERMIT_FEE_PER_DAY", "PM",
     ("issued", "active", "revoked"), ("Hot work permit", "Diving permit", "Night loading permit")),
    ("pilotage", "PilotJob", "job", "pilot job", "pilot jobs", "nautical_miles", "nautical mile", "draught_m",
     "PILOT_RATE_PER_NM", "PJ", ("booked", "underway", "cancelled"), ("Inbound coaster", "Outbound ferry", "Shifting berth")),
    ("towage", "TowJob", "tow", "tow job", "tow jobs", "tow_distance_nm", "nautical mile", "bollard_pull_t",
     "TOW_RATE_PER_NM", "TJ", ("requested", "towing", "abandoned"), ("Barge to slipway", "Dead ship shift", "Pontoon tow")),
    ("dredging", "DredgeLot", "dredge", "dredge lot", "dredge lots", "cubic_m", "cubic metre", "target_depth_m",
     "DREDGE_RATE_PER_M3", "DL", ("surveyed", "dredging", "backfilled"), ("Entrance channel", "Inner basin", "Fuel berth approach")),
    ("waste", "WasteCollection", "collection", "waste collection", "waste collections", "kilograms", "kilogram", "bins",
     "WASTE_RATE_PER_KG", "WC", ("scheduled", "collecting", "disposed"), ("Oily rags skip", "General waste", "Bilge water")),
    ("security", "Patrol", "patrol", "patrol", "patrols", "hours", "hour", "incidents", "SECURITY_HOURLY_RATE", "SP",
     ("rostered", "patrolling", "stood_down"), ("Night pontoon round", "Gate watch", "Boatyard round")),
    ("storage", "StorageSlot", "slot", "storage slot", "storage slots", "square_m", "square metre", "height_m",
     "STORAGE_RATE_PER_M2", "SS", ("empty", "let", "closed_off"), ("Shed 2 bay 1", "Shed 2 bay 2", "Open yard west")),
    ("cargo", "CargoLot", "cargo", "cargo lot", "cargo lots", "tonnes", "tonne", "pallets", "CARGO_RATE_PER_T", "CL",
     ("manifested", "handling", "released"), ("Timber bundles", "Aggregate bags", "Chandlery pallets")),
    ("customs", "Declaration", "declaration", "declaration", "declarations", "declared_items", "item", "duty_pct",
     "CUSTOMS_FEE_PER_ITEM", "CD", ("lodged", "inspected", "cleared"), ("Yacht spares", "Bonded stores", "Engine parts")),
    ("provisioning", "ProvisionOrder", "provision", "provision order", "provision orders", "crates", "crate", "chilled_crates",
     "PROVISION_RATE_PER_CRATE", "PO", ("ordered", "delivering", "fulfilled"), ("Galley dry stores", "Fresh produce", "Crew water")),
    ("charters", "Charter", "charter", "charter", "charters", "days", "day", "guests", "CHARTER_RATE_PER_DAY", "CH",
     ("quoted", "sailing", "completed"), ("Weekend sail", "Corporate day", "Fortnight cruise")),
    ("slipway", "Haulout", "haulout", "haul-out", "haul-outs", "tonnes_lifted", "tonne", "cradle_width_m",
     "SLIPWAY_RATE_PER_T", "HO", ("booked", "on_hard", "relaunched"), ("Antifoul and survey", "Keel repair", "Prop change")),
    ("buoys", "Buoy", "buoy", "buoy", "buoys", "service_hours", "hour", "chain_m", "BUOY_SERVICE_RATE", "BY",
     ("laid", "servicing", "recovered"), ("Fairway buoy", "Port hand 2", "Isolated danger")),
    ("lighting", "LightFixture", "fixture", "light fixture", "light fixtures", "kilowatt_hours", "kilowatt hour", "lumens_k",
     "LIGHTING_RATE_PER_KWH", "LF", ("installed", "lit", "removed"), ("Pontoon A floods", "Breakwater beacon", "Yard mast")),
    ("inspections", "Inspection", "inspection", "inspection", "inspections", "hours", "hour", "findings",
     "INSPECTION_HOURLY_RATE", "IN", ("scheduled", "underway", "signed_off"), ("Fire systems", "Pontoon chains", "Fuel berth")),
    ("insurance", "Policy", "policy", "policy", "policies", "insured_value_k", "thousand", "excess_k", "INSURANCE_RATE_PER_K",
     "IP", ("quoted", "in_force", "lapsed"), ("Marina liability", "Crane cover", "Pontoon hull cover")),
    ("anchorage", "Anchorage", "anchorage", "anchorage", "anchorages", "holding_days", "day", "swing_m",
     "ANCHORAGE_RATE_PER_DAY", "AN", ("vacant", "held", "closed"), ("Outer roads 1", "Outer roads 2", "Quarantine anchorage")),
    ("bunkering", "BunkerCall", "call", "bunker call", "bunker calls", "tonnes_delivered", "tonne", "sulphur_pct",
     "BUNKER_RATE_PER_T", "BK", ("nominated", "pumping", "completed"), ("Coaster bunkers", "Ferry top-up", "Tug bunkers")),
]
assert len({p[0] for p in POOL}) == len(POOL) == 26 and len({p[9] for p in POOL}) == 26


def camel(name: str) -> str:
    """snake_case to camelCase, keeping a leading underscore: `_set_status` -> `_setStatus`."""
    lead = "_" if name.startswith("_") else ""
    head, *rest = name.lstrip("_").split("_")
    return lead + head + "".join(w[:1].upper() + w[1:] for w in rest)


def q(value: float) -> float:
    """The generator's copy of core.money._quantise, so tests can carry exact expected values."""
    sign = -1 if value < 0 else 1
    scaled = abs(value) * 100
    whole = int(scaled)
    if scaled - whole >= 0.5 - 1e-9:
        whole += 1
    return sign * whole / 100


class Area:
    """Everything the templates need to know about one area of work, drawn from the seed."""

    def __init__(self, entry, index: int, seed: int, pocket: bool, prev: "Area | None"):
        (self.name, self.E, self.v, self.singular, self.plural, self.m, self.unit, self.x, self.RATE, self.prefix,
         statuses, self.demo_names) = entry
        self.index, self.pocket, self.prev = index, pocket, prev
        self.UP = self.RATE.split("_")[0]
        self.statuses = statuses
        self.S_OPEN, self.S_BUSY, self.S_CLOSED = (f"STATUS_{s.upper()}" for s in statuses)
        self.STATUSES = f"{self.UP}_STATUSES"
        rng = random.Random(f"{seed}:{self.name}")            # per area, so an area reads the same at every size
        self.rate = rng.randint(150, 4000) / 100
        self.min_charge = rng.randint(500, 3000) / 100
        self.long_days = rng.randint(5, 14)
        self.long_discount = float(rng.randint(5, 20))
        self.share = rng.randint(5, 30) / 100
        self.x_rate = rng.randint(50, 900) / 100
        self.x_limit = float(rng.randint(3, 40))
        self.surcharge_factor = rng.choice([0.25, 0.5, 0.75])
        self.surcharge_pct = float(rng.randint(10, 40))
        self.max_days = rng.randint(60, 365)
        self.base_variant = rng.choice([1, 2])
        self.surcharge_variant = rng.choice([1, 2])
        self.eligible_variant = rng.choice([1, 2])
        self.demo = [(rng.randint(40, 400) / 10, rng.randint(10, 100) / 10) for _ in range(3)]
        self.render_variant = rng.choice([1, 2])
        self.alert_variant = rng.choice([1, 2, 3])
        self.transitions_variant = rng.choice([1, 2, 3])
        for i in range(3):                                     # the demo extras stay under the limit
            m, x = self.demo[i]
            self.demo[i] = (m, min(x, self.x_limit - 0.5))
        self.has_legacy = False
        self.dup_table = self.dup_days = self.dup_range = False

    # names, camelCase in the pocket
    def n(self, snake: str) -> str:
        return camel(snake) if self.pocket else snake

    def fn(self) -> dict[str, str]:
        v = self.v
        names = {
            "unit_rate": f"{v}_unit_rate", "base_charge": f"{v}_base_charge", "surcharge": f"{v}_surcharge",
            "handling_fee": f"{v}_handling_fee", "quote": f"quote_{v}", "eligible": f"{v}_eligible",
            "legacy_quote": f"legacy_quote_{v}", "check_range": "_check_range", "elapsed": "_elapsed_days",
            "format_table": "_format_table",
            "summary": f"{v}_summary", "totals": f"{v}_totals_by_status", "grand_total": f"{v}_grand_total",
            "render": f"render_{v}_sheet", "rows": f"{v}_rows", "csv": f"{v}_csv", "json": f"{v}_json",
            "overdue": f"overdue_{self.plural.replace(' ', '_').replace('-', '_')}", "alert_lines": f"{v}_alert_lines",
            "attention": f"{v}_attention", "transitions": f"{v}_transitions", "audit": f"audit_{v}",
            "audit_report": f"{v}_audit_report",
            "charge_for": "charge_for", "charge_for_period": "charge_for_period", "set_status": "_set_status",
            "changes_for": "changes_for", "last_change": "last_change",
            "demo_service": "demo_service", "item_id": f"{v}_id", "extra_days": "extra_days",
        }
        return {k: self.n(s) for k, s in names.items()}

    def consts(self) -> dict[str, str]:
        up, X = self.UP, self.x.upper()
        return {"MIN": f"{up}_MIN_CHARGE", "LONG_DAYS": f"{up}_LONG_STAY_DAYS", "LONG_DISCOUNT": f"{up}_LONG_STAY_DISCOUNT",
                "SHARE": f"{up}_HANDLING_SHARE", "X_RATE": f"{up}_{X}_RATE", "X_LIMIT": f"{up}_{X}_LIMIT",
                "SURCHARGE_FACTOR": f"{up}_SURCHARGE_FACTOR", "SURCHARGE_PCT": f"{up}_SURCHARGE_PCT",
                "MAX_DAYS": f"{up}_MAX_DAYS", "COLUMNS": f"{up}_COLUMNS", "SHEET_HEADERS": f"{up}_SHEET_HEADERS"}

    def vars(self) -> dict[str, str]:
        d = {"a": self.name, "E": self.E, "v": self.v, "singular": self.singular, "plural": self.plural,
             "Plural": self.plural[:1].upper() + self.plural[1:], "m": self.m, "unit": self.unit, "x": self.x,
             "RATE": self.RATE, "PREFIX": self.prefix, "STATUSES": self.STATUSES,
             "S_OPEN": self.S_OPEN, "S_BUSY": self.S_BUSY, "S_CLOSED": self.S_CLOSED,
             "S_OPEN_word": self.statuses[0].replace("_", " "), "S_BUSY_word": self.statuses[1].replace("_", " "),
             "S_CLOSED_word": self.statuses[2].replace("_", " "),
             "rate": repr(self.rate), "min_charge": repr(self.min_charge), "long_days": str(self.long_days),
             "long_discount": repr(self.long_discount), "share": repr(self.share), "x_rate": repr(self.x_rate),
             "x_limit": repr(self.x_limit), "surcharge_factor": repr(self.surcharge_factor),
             "surcharge_pct": repr(self.surcharge_pct), "max_days": str(self.max_days),
             "Service": f"{self.E}Service", "History": f"{self.E}History"}
        for i, (m, x) in enumerate(self.demo, 1):
            d[f"demo{i}"], d[f"dm{i}"], d[f"dx{i}"] = self.demo_names[i - 1], repr(m), repr(x)
        d.update(self.fn())
        d.update(self.consts())
        if self.prev:
            d["prev"] = self.prev.name
            d["prev_unit_rate"] = self.prev.fn()["unit_rate"]
        return d

    # the same arithmetic as the generated rules, for expected values in the tests
    def base(self, m: float, x: float) -> float:
        charge = q(m * self.rate)
        if self.base_variant == 1:
            return self.min_charge if charge < self.min_charge else charge
        return q(charge + q(x * self.x_rate))

    def surcharge(self, m: float, x: float, busy: bool, days: int) -> float:
        base = self.base(m, x)
        if self.surcharge_variant == 1:
            if not busy:
                return 0.0
            return q(base * (max(days - self.long_days, 0) * self.surcharge_factor))
        if x <= self.x_limit:
            return 0.0
        return q(q(base * days) * (self.surcharge_pct / 100.0))

    def handling(self, m: float) -> float:
        return q(m * (self.prev.rate * self.share)) if self.prev else 0.0

    def quote(self, m: float, x: float, busy: bool, days: int) -> float:
        parts = [q(self.base(m, x) * days), self.surcharge(m, x, busy, days)]
        if self.prev:
            parts.append(self.handling(m))
        total = 0.0
        for p in parts:
            total += p
        total = q(total)
        if days >= self.long_days:
            total = q(total + q(total * (-self.long_discount / 100.0)))
        return total


# ----------------------------------------------------------------------------- templates

def T(text: str, **vars) -> str:
    return string.Template(text.lstrip("\n")).substitute(vars)


def mid(module: str, qual: str) -> str:
    return f"{PACKAGE}.{module}:{qual}"


CORE = {}

CORE["money"] = (r'''
"""Money arithmetic on floats rounded to cents. Every charge in Harborline passes through here."""

CENTS = 100
CURRENCY = "GBP"


def _quantise(value: float) -> float:
    """Round half up to two decimals, the way the finance office expects."""
    sign = -1 if value < 0 else 1
    scaled = abs(value) * CENTS
    whole = int(scaled)
    if scaled - whole >= 0.5 - 1e-9:
        whole += 1
    return sign * whole / CENTS


def round_money(value: float) -> float:
    """An amount as the ledger would record it."""
    return _quantise(float(value))


def to_cents(amount: float) -> int:
    """Whole cents in an amount, after rounding it as money."""
    rounded = round_money(amount)
    return int(rounded * CENTS + (0.5 if rounded >= 0 else -0.5))


def from_cents(cents: int) -> float:
    """The amount a number of cents is worth."""
    return round_money(cents / CENTS)


def multiply(amount: float, factor: float) -> float:
    """An amount scaled by a factor and rounded as money."""
    return round_money(amount * factor)


def add(*amounts: float) -> float:
    """The rounded sum of any number of amounts."""
    total = 0.0
    for amount in amounts:
        total += amount
    return round_money(total)


def percent_of(amount: float, pct: float) -> float:
    """`pct` percent of an amount; negative percentages give negative results."""
    return multiply(amount, pct / 100.0)


def apply_percent(amount: float, pct: float) -> float:
    """An amount with `pct` percent added (or taken off when negative)."""
    return add(amount, percent_of(amount, pct))


def format_money(amount: float) -> str:
    """`GBP 1,234.50`, with the sign in front of the currency."""
    cents = to_cents(amount)
    sign = "-" if cents < 0 else ""
    whole, rem = divmod(abs(cents), CENTS)
    return f"{sign}{CURRENCY} {whole:,}.{rem:02d}"


def split_evenly(amount: float, parts: int) -> list[float]:
    """Split an amount into `parts` shares that add up exactly; early shares get the odd cents."""
    if parts < 1:
        raise ValueError("cannot split into fewer than one part")
    cents = to_cents(amount)
    base, odd = divmod(cents, parts)
    return [from_cents(base + (1 if i < odd else 0)) for i in range(parts)]
''', {
    "_quantise": [], "round_money": ["_quantise"], "to_cents": ["round_money"], "from_cents": ["round_money"],
    "multiply": ["round_money"], "add": ["round_money"], "percent_of": ["multiply"], "apply_percent": ["add", "percent_of"],
    "format_money": ["to_cents"], "split_evenly": ["to_cents", "from_cents"],
})

CORE["clock"] = (r'''
"""Dates as ISO strings: parsing, spans and overlaps for stays, permits and rosters."""
import datetime

from harborline.core.validation import Invalid


def parse_date(text: str) -> datetime.date:
    """An ISO date (`2026-03-01`) as a date; anything else is Invalid."""
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        raise Invalid(f"not an ISO date: {text!r}") from None


def days_between(start: str, end: str) -> int:
    """Whole days from `start` to `end`; `end` may not come first."""
    first = parse_date(start)
    last = parse_date(end)
    if last < first:
        raise Invalid(f"end {end} is before start {start}")
    return (last - first).days


def add_days(text: str, days: int) -> str:
    """The ISO date `days` after (or before, when negative) a date."""
    return (parse_date(text) + datetime.timedelta(days=days)).isoformat()


def overlaps(a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
    """Whether two half-open date ranges share at least one day."""
    return parse_date(a_start) < parse_date(b_end) and parse_date(b_start) < parse_date(a_end)


def month_of(text: str) -> int:
    """The month number of an ISO date."""
    return parse_date(text).month


def is_weekend(text: str) -> bool:
    """Whether an ISO date falls on a Saturday or Sunday."""
    return parse_date(text).weekday() >= 5


def weeks_between(start: str, end: str) -> int:
    """Whole weeks from `start` to `end`. Kept from the old roster module; nothing uses it now."""
    return days_between(start, end) // 7
''', {
    "parse_date": [], "days_between": ["parse_date"], "add_days": ["parse_date"], "overlaps": ["parse_date"],
    "month_of": ["parse_date"], "is_weekend": ["parse_date"], "weeks_between": ["days_between"],
})

CORE["ids"] = (r'''
"""Record ids like `BR-0007-K`: a prefix for the area, a running number and a check letter."""
from harborline.core.validation import Invalid

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _checksum(code: str) -> str:
    """One check letter over a code, weighting each character by its position."""
    total = 0
    for position, char in enumerate(code, start=1):
        total += position * ord(char)
    return LETTERS[total % len(LETTERS)]


def _checksum_v1(code: str) -> str:
    """The first check scheme, unweighted. Superseded by `_checksum`; kept for reference only."""
    total = 0
    for char in code:
        total += ord(char)
    return LETTERS[total % len(LETTERS)]


def make_id(prefix: str, number: int) -> str:
    """A fresh id for the area `prefix` with running number `number`."""
    if number < 1:
        raise Invalid(f"id numbers start at 1, not {number}")
    code = f"{prefix}-{number:04d}"
    return f"{code}-{_checksum(code)}"


def parse_id(text: str) -> tuple[str, int]:
    """(prefix, number) from an id, without checking its check letter."""
    parts = text.split("-")
    if len(parts) != 3 or not parts[1].isdigit():
        raise Invalid(f"malformed id: {text!r}")
    return parts[0], int(parts[1])


def validate_id(text: str) -> str:
    """The id itself if its check letter is right; Invalid otherwise."""
    prefix, number = parse_id(text)
    if make_id(prefix, number) != text:
        raise Invalid(f"id {text!r} fails its check letter")
    return text


def prefix_of(text: str) -> str:
    """The area prefix of an id."""
    return parse_id(text)[0]
''', {
    "_checksum": [], "_checksum_v1": [], "make_id": ["_checksum"], "parse_id": [], "validate_id": ["parse_id", "make_id"],
    "prefix_of": ["parse_id"],
})

CORE["validation"] = (r'''
"""Argument checks shared by every area; each raises Invalid with a message naming the field."""


class Invalid(ValueError):
    """A value the office would not accept."""


def require_positive(value: float, label: str) -> float:
    """The value, if it is above zero."""
    if value <= 0:
        raise Invalid(f"{label} must be positive, got {value}")
    return value


def require_nonempty(value: str, label: str) -> str:
    """The value stripped of surrounding spaces, if anything is left."""
    cleaned = value.strip()
    if not cleaned:
        raise Invalid(f"{label} must not be empty")
    return cleaned


def require_in_range(value: float, low: float, high: float, label: str) -> float:
    """The value, if it lies within [low, high]."""
    if value < low:
        raise Invalid(f"{label} is below {low}: {value}")
    if value > high:
        raise Invalid(f"{label} is above {high}: {value}")
    return value


def require_one_of(value, allowed, label: str):
    """The value, if it is one of the allowed ones."""
    if value not in allowed:
        raise Invalid(f"{label} must be one of {', '.join(str(a) for a in allowed)}, got {value!r}")
    return value


def coerce_float(value, label: str) -> float:
    """A float from a number or a numeric string; anything else is Invalid."""
    try:
        return float(value)
    except (TypeError, ValueError):
        raise Invalid(f"{label} is not a number: {value!r}") from None
''', {
    "require_positive": [], "require_nonempty": [], "require_in_range": [], "require_one_of": [], "coerce_float": [],
})

CORE["text"] = (r'''
"""Plain-text helpers for sheets, slugs and lists printed in the office."""
import re


def slug(value: str) -> str:
    """Lower-case words joined by hyphens, for file names and keys."""
    words = re.findall(r"[A-Za-z0-9]+", value)
    return "-".join(w.lower() for w in words)


def pad(value: str, width: int, align: str = "left") -> str:
    """The value padded with spaces to `width`."""
    if align == "right":
        return value.rjust(width)
    return value.ljust(width)


def render_table(rows: list[list[str]], headers: list[str]) -> str:
    """Fixed-width text table with a header rule, as printed on the office sheets."""
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    lines = [" | ".join(pad(h, widths[i]) for i, h in enumerate(headers))]
    lines.append("-+-".join("-" * w for w in widths))
    for row in rows:
        lines.append(" | ".join(pad(cell, widths[i]) for i, cell in enumerate(row)))
    return "\n".join(lines)


def bullet_list(items: list[str]) -> str:
    """Items as `- item` lines; empty input gives an empty string."""
    return "\n".join(f"- {item}" for item in items)


def title_case(value: str) -> str:
    """Each word capitalised, the rest lower-case."""
    return " ".join(w[:1].upper() + w[1:].lower() for w in value.split())


def wrap_legacy(value: str, width: int) -> list[str]:
    """Greedy word wrap from the old receipt printer. Nothing prints receipts any more."""
    lines, current = [], ""
    for word in value.split():
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines
''', {
    "slug": [], "pad": [], "render_table": ["pad"], "bullet_list": [], "title_case": [], "wrap_legacy": [],
})

CORE["registry"] = (r'''
"""An in-memory store of records keyed by id, one per area, handing out ids in order."""
from harborline.core.ids import make_id


class NotFound(KeyError):
    """No record with that id."""


class Registry:
    """Records by id. Ids are made with the area prefix and a running number."""

    def __init__(self, prefix: str):
        self.prefix = prefix
        self._items = {}
        self._issued = 0

    def next_id(self) -> str:
        """A new id in this registry's series."""
        self._issued += 1
        return make_id(self.prefix, self._issued)

    def store(self, item_id: str, item) -> None:
        """Keep a record under its id, replacing any earlier one."""
        self._items[item_id] = item

    def lookup(self, item_id: str):
        """The record with this id; NotFound otherwise."""
        try:
            return self._items[item_id]
        except KeyError:
            raise NotFound(item_id) from None

    def all_items(self) -> list:
        """Every record, in id order."""
        return [self._items[key] for key in sorted(self._items)]

    def discard(self, item_id: str) -> bool:
        """Forget a record; True if there was one."""
        return self._items.pop(item_id, None) is not None

    def count(self) -> int:
        """How many records are kept."""
        return len(self._items)
''', {
    "Registry.__init__": [], "Registry.next_id": ["harborline.core.ids:make_id"], "Registry.store": [],
    "Registry.lookup": [], "Registry.all_items": [], "Registry.discard": [], "Registry.count": [],
})

CORE["compat"] = (r'''
"""Shims for the 2019 spreadsheet export. The spreadsheet is gone; nothing imports this module."""


def legacy_money_string(amount: float) -> str:
    """Amounts as the old export wrote them: no currency, comma decimal."""
    whole = int(abs(amount))
    cents = int(round((abs(amount) - whole) * 100))
    return f"{'-' if amount < 0 else ''}{whole},{cents:02d}"


def old_id_format(prefix: str, number: int) -> str:
    """Ids as the old export wrote them, without the check letter."""
    return f"{prefix}{number:05d}"
''', {"legacy_money_string": [], "old_id_format": []})

CORE_DEAD = ["clock:weeks_between", "ids:_checksum_v1", "text:wrap_legacy", "compat:legacy_money_string", "compat:old_id_format"]
CORE_DEAD_MODULE = "harborline.core.compat"

MODELS = r'''
"""Data for $plural: the record the rest of harborline.$a works on."""
from dataclasses import dataclass

$S_OPEN = "$s_open"
$S_BUSY = "$s_busy"
$S_CLOSED = "$s_closed"
$STATUSES = ($S_OPEN, $S_BUSY, $S_CLOSED)


@dataclass(frozen=True)
class $E:
    """One $singular as the harbour office records it."""

    id: str
    name: str
    $m: float
    $x: float
    status: str = $S_OPEN

    def label(self) -> str:
        """Short human label used on sheets and alerts."""
        return f"{self.name} [{self.id}]"
'''

RULES_HEAD = r'''
"""Pricing and eligibility rules for $plural."""
from harborline.core import money
from harborline.core.validation import require_positive
'''

RULES_BODY = {
    "unit_rate": r'''
def $unit_rate() -> float:
    """Current rate per $unit for $plural."""
    return $RATE
''',
    "base1": r'''
def $base_charge($v: $E) -> float:
    """Daily charge for one $singular before any surcharge, never below the minimum."""
    require_positive($v.$m, "$m")
    charge = money.multiply($v.$m, $unit_rate())
    if charge < $MIN:
        return $MIN
    return charge
''',
    "base2": r'''
def $base_charge($v: $E) -> float:
    """Daily charge for one $singular: the $unit rate plus the $x component."""
    require_positive($v.$m, "$m")
    metered = money.multiply($v.$m, $unit_rate())
    return money.add(metered, money.multiply($v.$x, $X_RATE))
''',
    "surcharge1": r'''
def $surcharge($v: $E, days: int) -> float:
    """Extra for a $singular that is $S_BUSY_word beyond the long-stay threshold."""
    require_positive(days, "days")
    if $v.status != $S_BUSY:
        return 0.0
    $extra_days = max(days - $LONG_DAYS, 0)
    return money.multiply($base_charge($v), $extra_days * $SURCHARGE_FACTOR)
''',
    "surcharge2": r'''
def $surcharge($v: $E, days: int) -> float:
    """Extra for a $singular whose $x is over the limit, as a share of the metered charge."""
    require_positive(days, "days")
    if $v.$x <= $X_LIMIT:
        return 0.0
    return money.percent_of(money.multiply($base_charge($v), days), $SURCHARGE_PCT)
''',
    "handling": r'''
def $handling_fee($v: $E) -> float:
    """Share of the $prev rate passed on to each $singular."""
    return money.multiply($v.$m, ${prev}_rules.$prev_unit_rate() * $SHARE)
''',
    "quote": r'''
def $quote($v: $E, days: int) -> float:
    """Total for keeping one $singular for `days` days, long stays discounted."""
$range_check    total = money.add(money.multiply($base_charge($v), days), $surcharge($v, days)$handling_arg)
    if days >= $LONG_DAYS:
        total = money.apply_percent(total, -$LONG_DISCOUNT)
    return total
''',
    "eligible1": r'''
def $eligible($v: $E) -> bool:
    """Whether a $singular may be charged at all."""
    return $v.status != $S_CLOSED and $v.$m > 0
''',
    "eligible2": r'''
def $eligible($v: $E) -> bool:
    """Whether a $singular may be charged at all."""
    if $v.status == $S_CLOSED:
        return False
    return $v.$x >= 0 and $v.$m > 0
''',
    "legacy": r'''
def $legacy_quote($v: $E, days: int) -> float:
    """The pre-2024 quote: no surcharge and no long-stay discount. Superseded by `$quote`."""
    require_positive(days, "days")
    return money.multiply($base_charge($v), days)
''',
    "check_range": r'''
def $check_range(value: float, low: float, high: float, label: str) -> float:
    """The value as a float, if it lies within [low, high]."""
    if value < low:
        raise Invalid(f"{label} must be at least {low}, got {value}")
    if value > high:
        raise Invalid(f"{label} must be at most {high}, got {value}")
    return float(value)
''',
}

SERVICE = r'''
"""$Plural bookkeeping: the live set of $plural and what each one owes."""
from dataclasses import replace

$clock_import
from harborline.core.registry import Registry
from harborline.core.validation import Invalid, require_nonempty, require_one_of, require_positive
from harborline.models.$a import $E, $STATUSES, $S_OPEN, $S_BUSY, $S_CLOSED
from harborline.$a import rules


class $Service:
    """Holds every $singular known to the office and answers questions about them."""

    def __init__(self):
        self._items = Registry("$PREFIX")

    def register(self, name: str, $m: float, $x: float) -> $E:
        """Add a new $singular; it starts out $S_OPEN_word."""
        require_nonempty(name, "name")
        require_positive($m, "$m")
        $v = $E(id=self._items.next_id(), name=name, $m=$m, $x=$x, status=$S_OPEN)
        self._items.store($v.id, $v)
        return $v

    def find(self, $item_id: str) -> $E:
        """The $singular with this id; NotFound otherwise."""
        return self._items.lookup($item_id)

    def active(self) -> list[$E]:
        """Every $singular that has not been $S_CLOSED_word, in id order."""
        return [$v for $v in self._items.all_items() if $v.status != $S_CLOSED]

    def begin(self, $item_id: str) -> $E:
        """Mark a $singular $S_BUSY_word."""
        return self.$set_status($item_id, $S_BUSY)

    def finish(self, $item_id: str) -> $E:
        """Mark a $singular $S_OPEN_word again."""
        return self.$set_status($item_id, $S_OPEN)

    def retire(self, $item_id: str) -> $E:
        """Take a $singular out of service for good; it stays on record but is no longer active."""
        return self.$set_status($item_id, $S_CLOSED)

    def $charge_for(self, $item_id: str, days: int) -> float:
        """What this $singular owes for `days` days."""
        $v = self.find($item_id)
        if not rules.$eligible($v):
            raise Invalid(f"$singular {$item_id} cannot be charged")
        return rules.$quote($v, days)

    def $charge_for_period(self, $item_id: str, start: str, end: str) -> float:
        """What this $singular owes between two ISO dates."""
        days = $days_call(start, end)
        require_positive(days, "days")
        return self.$charge_for($item_id, days)

    def $set_status(self, $item_id: str, status: str) -> $E:
        require_one_of(status, $STATUSES, "$singular status")
        $v = self.find($item_id)
        if $v.status == status:
            return $v
        updated = replace($v, status=status)
        self._items.store($item_id, updated)
        return updated
$elapsed_def

def $demo_service() -> $Service:
    """A service holding a few $plural, for the command line and the examples."""
    service = $Service()
    first = service.register("$demo1", $dm1, $dx1)
    service.begin(first.id)
    service.register("$demo2", $dm2, $dx2)
    service.register("$demo3", $dm3, $dx3)
    return service
'''

ELAPSED = r'''

def $elapsed(start: str, end: str) -> int:
    """Whole days from `start` to `end`; `end` may not come first."""
    first = parse_date(start)
    last = parse_date(end)
    if last < first:
        raise Invalid(f"end {end} is before start {start}")
    return (last - first).days
'''

REPORTS = r'''
"""Summaries of the $plural for the harbour master's morning sheet."""
$imports
from harborline.models.$a import $STATUSES$reports_status_import
from harborline.$a import rules
from harborline.$a.service import $Service

$SHEET_HEADERS = ["id", "name", "$m", "charge"]


def $summary(service: $Service, days: int = 1) -> dict:
    """One row per chargeable $singular: name, $m and what it owes for `days` days."""
    rows = {}
    for $v in service.active():
        if not rules.$eligible($v):
            continue
        rows[$v.id] = {"name": $v.name, "$m": $v.$m,
                       "charge": service.$charge_for($v.id, days)}
    return rows


def $totals(service: $Service) -> dict:
    """How many active $plural are in each status, every status listed."""
    counts = {status: 0 for status in $STATUSES}
    for $v in service.active():
        counts[$v.status] += 1
    return counts


def $grand_total(service: $Service, days: int = 1) -> float:
    """Everything the chargeable $plural owe together."""
    rows = $summary(service, days)
    return money.add(*(row["charge"] for row in rows.values()))


$render_def$format_table_def'''

RENDER = {
    1: r'''
def $render(service: $Service, days: int = 1) -> str:
    """The sheet as a plain-text table, one line per $singular in id order and a total line."""
    rows = $summary(service, days)
    lines = [[$item_id, row["name"], f"{row['$m']:g}", money.format_money(row["charge"])]
             for $item_id, row in sorted(rows.items())]
    lines.append(["total", "", "", money.format_money($grand_total(service, days))])
    return $table_fn(lines, $SHEET_HEADERS)
''',
    2: r'''
def $render(service: $Service, days: int = 1) -> str:
    """The sheet as a plain-text table: $S_BUSY_word $plural first, the largest $m first within a status, then a total line."""
    rows = $summary(service, days)
    rank = {status: index for index, status in enumerate($STATUSES)}
    ordered = sorted(service.active(), key=lambda $v: (-rank[$v.status], -$v.$m, $v.id))
    lines = [[$v.id, rows[$v.id]["name"], f"{rows[$v.id]['$m']:g}", money.format_money(rows[$v.id]["charge"])]
             for $v in ordered if $v.id in rows and $v.status != $S_CLOSED]
    lines.append(["total", "", "", money.format_money($grand_total(service, days))])
    return $table_fn(lines, $SHEET_HEADERS)
''',
}

FORMAT_TABLE = r'''

def $format_table(rows: list[list[str]], headers: list[str]) -> str:
    """Fixed-width text table for the $plural sheet."""
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    lines = [" | ".join(pad(h, widths[i]) for i, h in enumerate(headers))]
    lines.append("-+-".join("-" * w for w in widths))
    for row in rows:
        lines.append(" | ".join(pad(cell, widths[i]) for i, cell in enumerate(row)))
    return "\n".join(lines)
'''

EXPORTS = r'''
"""Rows, CSV and JSON exports of the $plural for other offices."""
import csv
import io
import json

from harborline.$a.service import $Service

$COLUMNS = ["id", "name", "$m", "$x", "status"]


def $rows(service: $Service) -> list[list[str]]:
    """One row per active $singular, every cell a string, in id order."""
    rows = []
    for $v in service.active():
        rows.append([$v.id, $v.name, f"{$v.$m:g}", f"{$v.$x:g}", $v.status])
    rows.sort()
    return rows


def $csv(service: $Service) -> str:
    """The active $plural as CSV text with a header line."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow($COLUMNS)
    writer.writerows($rows(service))
    return buffer.getvalue()


def $json(service: $Service) -> str:
    """The active $plural as a JSON list of objects, keys in column order."""
    records = [dict(zip($COLUMNS, row)) for row in $rows(service)]
    return json.dumps(records, indent=2, sort_keys=True)
'''

ALERTS = r'''
"""Overdue and attention alerts for $plural."""
from harborline.core import clock, money
from harborline.models.$a import $E, $S_BUSY
from harborline.$a import rules
from harborline.$a.service import $Service


def $overdue(service: $Service, since: str, today: str) -> list[$E]:
    """$Plural $S_BUSY_word since `since` for at least the long-stay threshold."""
    days = clock.days_between(since, today)
    out = []
    for $v in service.active():
        if $v.status == $S_BUSY and days >= rules.$LONG_DAYS:
            out.append($v)
    return out


$alert_lines_def

def $attention(service: $Service) -> list[$E]:
    """Active $plural that cannot be charged or whose $x is past the limit."""
    return [$v for $v in service.active() if not rules.$eligible($v) or $v.$x > rules.$X_LIMIT]
'''

ALERT_LINES = {
    1: r'''
def $alert_lines(service: $Service, since: str, today: str) -> list[str]:
    """One line per overdue $singular with its $m and what it owes so far."""
    days = clock.days_between(since, today)
    lines = []
    for $v in $overdue(service, since, today):
        owed = money.format_money(service.$charge_for($v.id, days))
        lines.append(f"{$v.label()} ({$v.$m:g} $unit) overdue after {days} days, owes {owed}")
    return lines
''',
    2: r'''
def $alert_lines(service: $Service, since: str, today: str) -> list[str]:
    """One line per overdue $singular; small amounts are reported as the minimum charge."""
    days = clock.days_between(since, today)
    lines = []
    for $v in $overdue(service, since, today):
        owed = service.$charge_for($v.id, days)
        if owed > rules.$MIN:
            lines.append(f"{$v.label()}: {money.format_money(owed)} owed after {days} days")
        else:
            lines.append(f"{$v.label()}: minimum charge of {money.format_money(rules.$MIN)} after {days} days")
    return lines
''',
    3: r'''
def $alert_lines(service: $Service, since: str, today: str) -> list[str]:
    """One line per overdue $singular, in label order, with what each owes so far."""
    days = clock.days_between(since, today)
    owed = {$v.id: service.$charge_for($v.id, days) for $v in $overdue(service, since, today)}
    lines = []
    for $v in $overdue(service, since, today):
        flag = " [over limit]" if $v.$x > rules.$X_LIMIT else ""
        lines.append(f"{$v.label()} ({$v.$m:g} $unit) has been $S_BUSY_word for {days} days "
                     f"and owes {money.format_money(owed[$v.id])}{flag}")
    lines.sort()
    return lines
''',
}

HISTORY = r'''
"""Status history of $plural: what changed and when."""
from harborline.core import clock
from harborline.core.validation import require_one_of
from harborline.models.$a import $STATUSES, $S_STATUS_IMPORT
from harborline.$a import rules


class $History:
    """Append-only record of status changes, keyed by $singular id."""

    def __init__(self):
        self._changes = {}

    def record(self, $item_id: str, status: str, when: str) -> None:
        """Note that a $singular entered `status` on the ISO date `when`."""
        require_one_of(status, $STATUSES, "$singular status")
        clock.parse_date(when)
        self._changes.setdefault($item_id, []).append((when, status))

    def $changes_for(self, $item_id: str) -> list[tuple[str, str]]:
        """Every recorded (date, status) for a $singular, oldest first."""
        return sorted(self._changes.get($item_id, []))

    def $last_change(self, $item_id: str) -> tuple[str, str] | None:
        """The most recent (date, status), or None when nothing was recorded."""
        changes = self.$changes_for($item_id)
        return changes[-1] if changes else None


$transitions_def'''

TRANSITIONS = {
    1: r'''
def $transitions(history: $History, $item_id: str) -> list[str]:
    """Readable `old -> new` steps for a $singular, with the days between them; long $S_BUSY_word spells are marked."""
    steps = []
    changes = history.$changes_for($item_id)
    for (earlier, before), (later, after) in zip(changes, changes[1:]):
        gap = clock.days_between(earlier, later)
        arrow = "<-" if $STATUSES.index(after) < $STATUSES.index(before) else "->"
        note = " (long stay)" if before == $S_BUSY and gap >= rules.$LONG_DAYS else ""
        steps.append(f"{before} {arrow} {after} after {gap} days{note}")
    return steps
''',
    2: r'''
def $transitions(history: $History, $item_id: str) -> list[str]:
    """Readable `old -> new` steps for a $singular; the step into $S_CLOSED_word is final, long spells are marked."""
    steps = []
    changes = history.$changes_for($item_id)
    for index in range(1, len(changes)):
        (earlier, before), (later, after) = changes[index - 1], changes[index]
        gap = clock.days_between(earlier, later)
        if after == $S_CLOSED:
            steps.append(f"{before} -> {after} after {gap} days (final)")
        elif $STATUSES.index(after) < $STATUSES.index(before):
            steps.append(f"{before} -> {after} after {gap} days (reverted)")
        elif gap >= rules.$LONG_DAYS:
            steps.append(f"{before} -> {after} after {gap} days (long stay)")
        else:
            steps.append(f"{before} -> {after} after {gap} days")
    return steps
''',
    3: r'''
def $transitions(history: $History, $item_id: str) -> list[str]:
    """Readable `old -> new` steps for a $singular, walking the changes once; long $S_BUSY_word spells are marked."""
    changes = history.$changes_for($item_id)
    if not changes:
        return []
    steps = []
    previous_date, previous_status = changes[0]
    for when, status in changes[1:]:
        gap = clock.days_between(previous_date, when)
        marker = " (long stay)" if gap >= rules.$LONG_DAYS and previous_status == $S_BUSY else ""
        if $STATUSES.index(status) < $STATUSES.index(previous_status):
            marker = " (reverted)"
        steps.append(f"{previous_status} -> {status} after {gap} days{marker}")
        previous_date, previous_status = when, status
    return steps
''',
}

AUDIT = r'''
"""Audit findings for $plural, combining the alerts, the rules and the counts."""
from harborline.core import text
from harborline.models.$a import $S_BUSY
from harborline.$a import alerts, reports, rules
from harborline.$a.service import $Service


def $audit(service: $Service, since: str, today: str) -> list[str]:
    """Everything an auditor should look at: overdue $plural, ones needing attention, and idle days."""
    findings = []
    for $v in alerts.$overdue(service, since, today):
        findings.append(f"overdue: {$v.label()}")
    for $v in alerts.$attention(service):
        findings.append(f"attention: {$v.label()} ($x {$v.$x:g}, limit {rules.$X_LIMIT:g})")
    counts = reports.$totals(service)
    if counts[$S_BUSY] == 0:
        findings.append("no $singular is $S_BUSY_word today")
    return findings


def $audit_report(service: $Service, since: str, today: str) -> str:
    """The findings as a bullet list, or a line saying there are none."""
    return text.bullet_list($audit(service, since, today)) or "no findings"
'''

AREA_INIT = r'''
"""$Plural: $modules."""
'''

AREA_TESTS = r'''
"""Tests for harborline.$a."""
$std_imports

from harborline.core import money
from harborline.core.registry import NotFound
from harborline.core.validation import Invalid
from harborline.models.$a import $E, $S_OPEN, $S_BUSY, $S_CLOSED
from harborline.$a import rules
from harborline.$a.service import $Service, $demo_service
from harborline.$a import reports
$extra_imports

def make(status=$S_OPEN, $m=$tm, $x=$tx):
    return $E(id="$PREFIX-0001-A", name="Test $singular", $m=$m, $x=$x, status=status)


class RulesTest(unittest.TestCase):
    def test_unit_rate_is_the_constant(self):
        self.assertEqual(rules.$unit_rate(), rules.$RATE)

    def test_base_charge(self):
        self.assertAlmostEqual(rules.$base_charge(make()), $base_expected, places=6)

    def test_base_charge_small_$m(self):
        self.assertAlmostEqual(rules.$base_charge(make($m=$small_m)), $small_expected, places=6)

    def test_base_charge_rejects_zero_$m(self):
        with self.assertRaises(Invalid):
            rules.$base_charge(make($m=0))

    def test_surcharge_when_nothing_applies(self):
        self.assertEqual(rules.$surcharge(make(), 3), 0.0)

    def test_surcharge_when_it_applies(self):
        self.assertAlmostEqual(rules.$surcharge($surcharge_entity, $surcharge_days), $surcharge_expected, places=6)

    def test_quote_short_stay(self):
        self.assertAlmostEqual(rules.$quote(make(), 2), $quote_short, places=6)

    def test_quote_long_stay_is_discounted(self):
        days = rules.$LONG_DAYS + 3
        undiscounted = money.add(money.multiply(rules.$base_charge(make()), days), rules.$surcharge(make(), days)$undiscounted_extra)
        self.assertLess(rules.$quote(make(), days), undiscounted)
        self.assertAlmostEqual(rules.$quote(make(), days), $quote_long, places=6)

    def test_quote_just_under_long_stay_is_not_discounted(self):
        days = rules.$LONG_DAYS - 1
        self.assertGreaterEqual(rules.$quote(make(), days), money.multiply(rules.$base_charge(make()), days))
$handling_test
    def test_eligible(self):
        self.assertTrue(rules.$eligible(make()))
        self.assertFalse(rules.$eligible(make(status=$S_CLOSED)))
$range_test

class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.service = $Service()
        self.first = self.service.register("First $singular", $tm, $tx)
        self.second = self.service.register("Second $singular", $tm2, $tx)

    def test_ids_follow_the_area_prefix(self):
        self.assertTrue(self.first.id.startswith("$PREFIX-0001-"))
        self.assertTrue(self.second.id.startswith("$PREFIX-0002-"))
        self.assertEqual(self.first.label(), f"First $singular [{self.first.id}]")

    def test_register_validates(self):
        with self.assertRaises(Invalid):
            self.service.register("   ", $tm, $tx)
        with self.assertRaises(Invalid):
            self.service.register("Bad", 0, $tx)

    def test_find_and_not_found(self):
        self.assertEqual(self.service.find(self.first.id), self.first)
        with self.assertRaises(NotFound):
            self.service.find("$PREFIX-9999-Z")

    def test_status_changes(self):
        self.assertEqual(self.service.begin(self.first.id).status, $S_BUSY)
        self.assertEqual(self.service.finish(self.first.id).status, $S_OPEN)
        self.assertEqual(self.service.finish(self.first.id).status, $S_OPEN)
        self.assertEqual(self.service.retire(self.second.id).status, $S_CLOSED)
        self.assertEqual([item.id for item in self.service.active()], [self.first.id])

    def test_charge_for(self):
        self.assertAlmostEqual(self.service.$charge_for(self.first.id, 2), rules.$quote(self.first, 2), places=6)
        self.service.retire(self.first.id)
        with self.assertRaises(Invalid):
            self.service.$charge_for(self.first.id, 2)

    def test_charge_for_period(self):
        expected = self.service.$charge_for(self.first.id, 3)
        self.assertAlmostEqual(self.service.$charge_for_period(self.first.id, "2026-03-01", "2026-03-04"), expected, places=6)
        with self.assertRaises(Invalid):
            self.service.$charge_for_period(self.first.id, "2026-03-04", "2026-03-04")

    def test_demo_service(self):
        service = $demo_service()
        self.assertEqual(len(service.active()), 3)
        self.assertEqual(service.active()[0].status, $S_BUSY)


class ReportsTest(unittest.TestCase):
    def setUp(self):
        self.service = $demo_service()

    def test_summary_rows(self):
        rows = reports.$summary(self.service, 2)
        self.assertEqual(sorted(rows), [item.id for item in self.service.active()])
        first = self.service.active()[0]
        self.assertEqual(rows[first.id]["name"], first.name)
        self.assertAlmostEqual(rows[first.id]["charge"], self.service.$charge_for(first.id, 2), places=6)

    def test_totals_by_status(self):
        counts = reports.$totals(self.service)
        self.assertEqual(counts, {$S_OPEN: 2, $S_BUSY: 1, $S_CLOSED: 0})

    def test_grand_total(self):
        rows = reports.$summary(self.service)
        self.assertAlmostEqual(reports.$grand_total(self.service), money.add(*(r["charge"] for r in rows.values())), places=6)

    def test_render_sheet(self):
        sheet = reports.$render(self.service, 2)
        self.assertIn("total", sheet)
        self.assertIn("$m", sheet.splitlines()[0])
        self.assertEqual(len(sheet.splitlines()), 6)
$extra_tests

if __name__ == "__main__":
    unittest.main()
'''

HANDLING_TEST = r'''
    def test_handling_fee_follows_the_${prev}_rate(self):
        self.assertAlmostEqual(rules.$handling_fee(make()), $handling_expected, places=6)
'''

RANGE_TEST = r'''
    def test_quote_rejects_absurd_stays(self):
        with self.assertRaises(Invalid):
            rules.$quote(make(), rules.$MAX_DAYS + 1)
        with self.assertRaises(Invalid):
            rules.$check_range(5, 10, 20, "value")
        self.assertEqual(rules.$check_range(15, 10, 20, "value"), 15)
'''

EXPORTS_TEST = r'''

class ExportsTest(unittest.TestCase):
    def setUp(self):
        self.service = $demo_service()

    def test_rows(self):
        rows = exports.$rows(self.service)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0][0], self.service.active()[0].id)
        self.assertTrue(all(isinstance(cell, str) for row in rows for cell in row))

    def test_csv(self):
        text = exports.$csv(self.service)
        self.assertEqual(text.splitlines()[0], ",".join(exports.$COLUMNS))
        self.assertEqual(len(text.splitlines()), 4)

    def test_json(self):
        records = json.loads(exports.$json(self.service))
        self.assertEqual(len(records), 3)
        self.assertEqual(sorted(records[0]), sorted(exports.$COLUMNS))
'''

ALERTS_TEST = r'''

class AlertsTest(unittest.TestCase):
    def setUp(self):
        self.service = $demo_service()
        self.busy = self.service.active()[0]

    def test_overdue_after_the_threshold(self):
        today = clock.add_days("2026-03-01", rules.$LONG_DAYS + 2)
        self.assertEqual([item.id for item in alerts.$overdue(self.service, "2026-03-01", today)], [self.busy.id])

    def test_not_overdue_before_the_threshold(self):
        today = clock.add_days("2026-03-01", rules.$LONG_DAYS - 1)
        self.assertEqual(alerts.$overdue(self.service, "2026-03-01", today), [])

    def test_alert_lines_name_the_$v(self):
        today = clock.add_days("2026-03-01", rules.$LONG_DAYS + 2)
        lines = alerts.$alert_lines(self.service, "2026-03-01", today)
        self.assertEqual(len(lines), 1)
        self.assertIn(self.busy.label(), lines[0])
        self.assertIn("GBP", lines[0])

    def test_attention(self):
        self.assertEqual(alerts.$attention(self.service), [])
        over = self.service.register("Over the limit", $tm, rules.$X_LIMIT + 1)
        retired = self.service.register("Retiring", $tm, $tx)
        self.service.retire(retired.id)
        self.assertEqual([item.id for item in alerts.$attention(self.service)], [over.id])
'''

HISTORY_TEST = r'''

class HistoryTest(unittest.TestCase):
    def test_record_and_read_back(self):
        hist = history.$History()
        self.assertIsNone(hist.$last_change("$PREFIX-0001-A"))
        hist.record("$PREFIX-0001-A", $S_BUSY, "2026-03-05")
        hist.record("$PREFIX-0001-A", $S_OPEN, "2026-03-01")
        self.assertEqual(hist.$changes_for("$PREFIX-0001-A"), [("2026-03-01", $S_OPEN), ("2026-03-05", $S_BUSY)])
        self.assertEqual(hist.$last_change("$PREFIX-0001-A"), ("2026-03-05", $S_BUSY))

    def test_record_validates(self):
        hist = history.$History()
        with self.assertRaises(Invalid):
            hist.record("$PREFIX-0001-A", "nonsense", "2026-03-01")
        with self.assertRaises(Invalid):
            hist.record("$PREFIX-0001-A", $S_BUSY, "yesterday")

    def test_transitions(self):
        hist = history.$History()
        hist.record("$PREFIX-0001-A", $S_OPEN, "2026-03-01")
        hist.record("$PREFIX-0001-A", $S_BUSY, "2026-03-03")
        hist.record("$PREFIX-0001-A", $S_CLOSED, clock.add_days("2026-03-03", rules.$LONG_DAYS))
        steps = history.$transitions(hist, "$PREFIX-0001-A")
        self.assertEqual(steps[0], f"{$S_OPEN} -> {$S_BUSY} after 2 days")
        self.assertTrue(steps[1].endswith("$last_step_suffix"))
        self.assertEqual(history.$transitions(hist, "$PREFIX-0002-B"), [])
'''

AUDIT_TEST = r'''

class AuditTest(unittest.TestCase):
    def test_audit_findings(self):
        service = $demo_service()
        today = clock.add_days("2026-03-01", rules.$LONG_DAYS + 1)
        findings = audit.$audit(service, "2026-03-01", today)
        self.assertEqual(len(findings), 1)
        self.assertTrue(findings[0].startswith("overdue: "))
        self.assertIn("- overdue: ", audit.$audit_report(service, "2026-03-01", today))

    def test_audit_report_when_clean(self):
        service = $Service()
        item = service.register("Only one", $tm, $tx)
        service.begin(item.id)
        self.assertEqual(audit.$audit_report(service, "2026-03-01", "2026-03-02"), "no findings")
'''

CORE_TESTS = {
    "test_core_money.py": (r'''
"""Tests for harborline.core.money."""
import unittest

from harborline.core import money


class MoneyTest(unittest.TestCase):
    def test_round_half_up(self):
        self.assertEqual(money.round_money(2.345), 2.35)
        self.assertEqual(money.round_money(2.344), 2.34)
        self.assertEqual(money.round_money(-2.345), -2.35)

    def test_cents(self):
        self.assertEqual(money.to_cents(12.34), 1234)
        self.assertEqual(money.to_cents(-0.01), -1)
        self.assertEqual(money.from_cents(1234), 12.34)

    def test_multiply_and_add(self):
        self.assertEqual(money.multiply(12.5, 4.25), 53.13)
        self.assertEqual(money.add(1.1, 2.2), 3.3)
        self.assertEqual(money.add(), 0.0)

    def test_percentages(self):
        self.assertEqual(money.percent_of(200, 10), 20.0)
        self.assertEqual(money.apply_percent(200, -10), 180.0)
        self.assertEqual(money.apply_percent(80, 12.5), 90.0)

    def test_format(self):
        self.assertEqual(money.format_money(1234.5), "GBP 1,234.50")
        self.assertEqual(money.format_money(-3), "-GBP 3.00")

    def test_split_evenly(self):
        self.assertEqual(money.split_evenly(10.0, 3), [3.34, 3.33, 3.33])
        with self.assertRaises(ValueError):
            money.split_evenly(1.0, 0)
''', ["money:round_money", "money:to_cents", "money:from_cents", "money:multiply", "money:add", "money:percent_of",
      "money:apply_percent", "money:format_money", "money:split_evenly"]),
    "test_core_clock.py": (r'''
"""Tests for harborline.core.clock."""
import datetime
import unittest

from harborline.core import clock
from harborline.core.validation import Invalid


class ClockTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(clock.parse_date("2026-03-01"), datetime.date(2026, 3, 1))
        with self.assertRaises(Invalid):
            clock.parse_date("1st March")

    def test_days_between(self):
        self.assertEqual(clock.days_between("2026-03-01", "2026-03-15"), 14)
        self.assertEqual(clock.days_between("2026-03-01", "2026-03-01"), 0)
        with self.assertRaises(Invalid):
            clock.days_between("2026-03-15", "2026-03-01")

    def test_add_days(self):
        self.assertEqual(clock.add_days("2026-02-27", 3), "2026-03-02")
        self.assertEqual(clock.add_days("2026-03-01", -1), "2026-02-28")

    def test_overlaps(self):
        self.assertTrue(clock.overlaps("2026-03-01", "2026-03-10", "2026-03-09", "2026-03-20"))
        self.assertFalse(clock.overlaps("2026-03-01", "2026-03-10", "2026-03-10", "2026-03-20"))

    def test_month_and_weekend(self):
        self.assertEqual(clock.month_of("2026-07-04"), 7)
        self.assertTrue(clock.is_weekend("2026-11-28"))
        self.assertFalse(clock.is_weekend("2026-11-30"))
''', ["clock:parse_date", "clock:days_between", "clock:add_days", "clock:overlaps", "clock:month_of", "clock:is_weekend"]),
    "test_core_ids.py": (r'''
"""Tests for harborline.core.ids."""
import unittest

from harborline.core import ids
from harborline.core.validation import Invalid


class IdsTest(unittest.TestCase):
    def test_make_and_parse(self):
        made = ids.make_id("BR", 7)
        self.assertTrue(made.startswith("BR-0007-"))
        self.assertEqual(ids.parse_id(made), ("BR", 7))
        self.assertEqual(ids.prefix_of(made), "BR")

    def test_validate(self):
        made = ids.make_id("MO", 12)
        self.assertEqual(ids.validate_id(made), made)
        wrong = made[:-1] + ("A" if made[-1] != "A" else "B")
        with self.assertRaises(Invalid):
            ids.validate_id(wrong)

    def test_rejects_bad_input(self):
        with self.assertRaises(Invalid):
            ids.make_id("BR", 0)
        with self.assertRaises(Invalid):
            ids.parse_id("BR7")
''', ["ids:make_id", "ids:parse_id", "ids:prefix_of", "ids:validate_id"]),
    "test_core_validation.py": (r'''
"""Tests for harborline.core.validation."""
import unittest

from harborline.core.validation import Invalid, coerce_float, require_in_range, require_nonempty, require_one_of, require_positive


class ValidationTest(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(require_positive(2.5, "x"), 2.5)
        with self.assertRaises(Invalid):
            require_positive(0, "x")

    def test_nonempty(self):
        self.assertEqual(require_nonempty("  quay ", "name"), "quay")
        with self.assertRaises(Invalid):
            require_nonempty("  ", "name")

    def test_in_range(self):
        self.assertEqual(require_in_range(5, 1, 10, "x"), 5)
        with self.assertRaises(Invalid):
            require_in_range(0, 1, 10, "x")
        with self.assertRaises(Invalid):
            require_in_range(11, 1, 10, "x")

    def test_one_of_and_coerce(self):
        self.assertEqual(require_one_of("a", ("a", "b"), "x"), "a")
        with self.assertRaises(Invalid):
            require_one_of("c", ("a", "b"), "x")
        self.assertEqual(coerce_float("2.5", "x"), 2.5)
        with self.assertRaises(Invalid):
            coerce_float("two", "x")
''', ["validation:require_positive", "validation:require_nonempty", "validation:require_in_range",
      "validation:require_one_of", "validation:coerce_float"]),
    "test_core_text.py": (r'''
"""Tests for harborline.core.text."""
import unittest

from harborline.core import text


class TextTest(unittest.TestCase):
    def test_slug_and_title(self):
        self.assertEqual(text.slug("North Quay 1"), "north-quay-1")
        self.assertEqual(text.title_case("north QUAY"), "North Quay")

    def test_pad(self):
        self.assertEqual(text.pad("ab", 4), "ab  ")
        self.assertEqual(text.pad("ab", 4, "right"), "  ab")

    def test_table(self):
        table = text.render_table([["BR-1", "12.5"], ["BR-22", "3"]], ["id", "m"])
        self.assertEqual(table.splitlines(), ["id    | m   ", "------+-----", "BR-1  | 12.5", "BR-22 | 3   "])

    def test_bullets(self):
        self.assertEqual(text.bullet_list(["a", "b"]), "- a\n- b")
        self.assertEqual(text.bullet_list([]), "")
''', ["text:slug", "text:title_case", "text:pad", "text:render_table", "text:bullet_list"]),
    "test_core_registry.py": (r'''
"""Tests for harborline.core.registry."""
import unittest

from harborline.core.registry import NotFound, Registry


class RegistryTest(unittest.TestCase):
    def test_ids_and_storage(self):
        reg = Registry("BR")
        first, second = reg.next_id(), reg.next_id()
        self.assertTrue(first.startswith("BR-0001-") and second.startswith("BR-0002-"))
        reg.store(second, "b")
        reg.store(first, "a")
        self.assertEqual(reg.lookup(first), "a")
        self.assertEqual(reg.all_items(), ["a", "b"])
        self.assertEqual(reg.count(), 2)

    def test_discard_and_not_found(self):
        reg = Registry("BR")
        item = reg.next_id()
        reg.store(item, "x")
        self.assertTrue(reg.discard(item))
        self.assertFalse(reg.discard(item))
        with self.assertRaises(NotFound):
            reg.lookup(item)
''', ["registry:Registry.__init__", "registry:Registry.next_id", "registry:Registry.store", "registry:Registry.lookup",
      "registry:Registry.all_items", "registry:Registry.count", "registry:Registry.discard"]),
}

CLI_TEST = r'''
"""Tests for the command line."""
import contextlib
import io
import unittest

from harborline import cli


class CliTest(unittest.TestCase):
    def test_areas(self):
        self.assertEqual(cli.available_areas(), $areas)

    def test_sheet(self):
        sheet = cli.sheet_for("$first", 2)
        self.assertIn("total", sheet)
        with self.assertRaises(SystemExit):
            cli.sheet_for("nowhere", 1)

    def test_main(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["$first", "--days", "3"]), 0)
        self.assertIn("GBP", out.getvalue())
'''

README = r'''
# Harborline

The back office of a small marina and port, as a Python package with no dependencies beyond the
standard library. One subpackage per area of work ($area_list); each has pricing rules, a service
that keeps the live records, and the reports the harbour master reads in the morning. Shared
helpers for money, dates, ids, validation and text live in `harborline/core/`, and the record for
each area in `harborline/models/`.

    python -m harborline.cli $first --days 3
    python -m unittest discover -s tests -t . -q

## Layout

| Folder | What is in it |
|---|---|
| `harborline/core/` | money arithmetic, ISO date helpers, record ids, argument checks, text tables, the in-memory registry |
| `harborline/models/` | one frozen data class per area |
| `harborline/<area>/` | $slot_desc |
| `harborline/cli.py` | prints an area's morning sheet |
| `tests/` | unit tests, one module per area plus the core |

Charges are quoted per day from each area's rate, with a minimum or a second metered component,
a surcharge for long or over-limit stays, a long-stay discount, and from the second area on a
handling share of the previous area's rate.
'''

SLOT_DESC = {
    "rules": "`rules.py` prices and eligibility", "service": "`service.py` the live records and what each owes",
    "reports": "`reports.py` the morning sheet", "exports": "`exports.py` rows, CSV and JSON",
    "alerts": "`alerts.py` overdue and attention lists", "history": "`history.py` status changes over time",
    "audit": "`audit.py` findings for the auditor",
}


# ----------------------------------------------------------------------------- generation

class Repo:
    """The files of one generated repository and the manifest built alongside them."""

    def __init__(self, seed: int, size: str):
        self.seed, self.size = seed, size
        self.params = dict(SIZES[size])
        self.files: dict[str, str] = {}
        self.functions: dict[str, dict] = {}      # id -> {"path", "calls": [...]}
        self.module_refs: dict[str, set[str]] = {}
        self.module_kind: dict[str, str] = {}
        self.module_path: dict[str, str] = {}
        self.classes: dict[str, list[str]] = {}
        self.planted = {"duplicates": [], "dead_code": {"functions": [], "modules": []}, "naming_pocket": {}}
        self.areas: list[Area] = []

    # bookkeeping
    def add(self, path: str, text: str, kind: str, module: str, refs: list[str] = (), classes: list[str] = ()) -> None:
        self.files[path] = text.lstrip("\n")
        self.module_kind[module], self.module_path[module] = kind, path
        self.module_refs[module] = set(refs)
        self.classes[module] = list(classes)

    def fn(self, module: str, qual: str, calls: list[str]) -> str:
        fid = mid(module, qual)
        self.functions[fid] = {"module": f"{PACKAGE}.{module}", "calls": sorted(set(calls))}
        self.module_refs[f"{PACKAGE}.{module}"].update(calls)
        return fid


def _core_ids(short: list[str]) -> list[str]:
    """`money:multiply` -> `harborline.core.money:multiply`; bare names resolve inside the given module."""
    return [f"{PACKAGE}.core.{s}" for s in short]


def build(seed: int, size: str) -> Repo:
    repo = Repo(seed, size)
    rng = random.Random(f"{seed}:order")
    order = list(range(len(POOL)))
    rng.shuffle(order)
    n_areas, k = repo.params["areas"], repo.params["modules_per_area"]
    slots = SLOTS[:k]
    plant = random.Random(f"{seed}:{size}:plant")
    pocket_index = plant.randrange(n_areas)
    dup_table_i = plant.randrange(n_areas)
    dup_days_i = plant.randrange(n_areas)
    dup_range_i = plant.randrange(n_areas)
    legacy_every = 4
    legacy_offset = plant.randrange(legacy_every)

    prev = None
    for i in range(n_areas):
        area = Area(POOL[order[i]], i, seed, pocket=(i == pocket_index), prev=prev)
        area.dup_table, area.dup_days, area.dup_range = (i == dup_table_i), (i == dup_days_i), (i == dup_range_i)
        area.has_legacy = (i % legacy_every == legacy_offset)
        repo.areas.append(area)
        prev = area

    # package roots
    repo.add(f"{PACKAGE}/__init__.py",
             '"""Harborline: the back office of a small marina and port, one subpackage per area of work."""\n\n'
             '__version__ = "0.4.1"\n', "package", PACKAGE.replace(PACKAGE, PACKAGE))
    repo.module_path[PACKAGE] = f"{PACKAGE}/__init__.py"
    repo.add(f"{PACKAGE}/core/__init__.py", '"""Helpers every area shares: money, dates, ids, checks, text and the registry."""\n',
             "package", f"{PACKAGE}.core")
    repo.add(f"{PACKAGE}/models/__init__.py", '"""One frozen data class per area of work."""\n', "package", f"{PACKAGE}.models")

    # core
    for name, (text, calls) in CORE.items():
        module = f"core.{name}"
        classes = re.findall(r"^class (\w+)", text, re.M)
        repo.add(f"{PACKAGE}/core/{name}.py", text, "source", f"{PACKAGE}.{module}", classes=classes)
        for qual, callees in calls.items():
            resolved = [c if ":" in c else mid(module, c) for c in callees]
            repo.fn(module, qual, resolved)
    repo.planted["dead_code"]["functions"] += [f"{PACKAGE}.core.{d}" for d in CORE_DEAD]
    repo.planted["dead_code"]["modules"].append(CORE_DEAD_MODULE)

    for area in repo.areas:
        _gen_area(repo, area, slots)

    _gen_cli(repo)
    _gen_tests(repo, slots)

    pocket = repo.areas[pocket_index]
    pocket_modules = [f"{PACKAGE}.models.{pocket.name}"] if False else []
    pocket_modules = sorted(m for m in repo.module_kind if m.startswith(f"{PACKAGE}.{pocket.name}.") or m == f"{PACKAGE}.{pocket.name}")
    repo.planted["naming_pocket"] = {
        "area": pocket.name, "convention": "camelCase", "package_convention": "snake_case",
        "modules": [m for m in pocket_modules if repo.module_kind[m] == "source"],
        "functions": sorted(f for f in repo.functions if repo.functions[f]["module"] in pocket_modules
                            and _camel_part(f.split(":")[1])),
    }

    repo.files["README.md"] = T(README, area_list=", ".join(a.name for a in repo.areas), first=repo.areas[0].name,
                                slot_desc="; ".join(SLOT_DESC[s] for s in slots))
    repo.files[".gitignore"] = "__pycache__/\n*.pyc\n"
    return repo


def _camel_part(qual: str) -> bool:
    name = qual.split(".")[-1]
    return any(c.isupper() for c in name)


def _gen_area(repo: Repo, area: Area, slots: tuple) -> None:
    a, V = area.name, area.vars()
    F, C = area.fn(), area.consts()
    pkg = f"{PACKAGE}.{a}"
    core = lambda *ids: _core_ids(list(ids))

    # models
    s_open, s_busy, s_closed = area.statuses
    repo.add(f"{PACKAGE}/models/{a}.py", T(MODELS, s_open=s_open, s_busy=s_busy, s_closed=s_closed, **V),
             "source", f"{PACKAGE}.models.{a}", classes=[area.E])
    repo.fn(f"models.{a}", f"{area.E}.label", [])

    repo.add(f"{PACKAGE}/{a}/__init__.py", T(AREA_INIT, modules=", ".join(slots), **V), "package", pkg)

    # rules
    rules_mod = f"{a}.rules"
    head = T(RULES_HEAD, **V)
    if area.dup_range:
        head = head.replace("from harborline.core.validation import require_positive",
                            "from harborline.core.validation import Invalid, require_positive")
    imports = [f"from harborline.models.{a} import {area.E}"]
    needed = {area.S_BUSY} if area.surcharge_variant == 1 else set()
    needed.add(area.S_CLOSED)
    imports[0] = f"from harborline.models.{a} import " + ", ".join([area.E] + sorted(needed))
    if area.prev:
        imports.append(f"from harborline.{area.prev.name} import rules as {area.prev.name}_rules")
    consts = [f"{area.RATE} = {V['rate']}", f"{C['MIN']} = {V['min_charge']}", f"{C['LONG_DAYS']} = {V['long_days']}",
              f"{C['LONG_DISCOUNT']} = {V['long_discount']}", f"{C['X_RATE']} = {V['x_rate']}",
              f"{C['X_LIMIT']} = {V['x_limit']}"]
    if area.surcharge_variant == 1:
        consts.append(f"{C['SURCHARGE_FACTOR']} = {V['surcharge_factor']}")
    else:
        consts.append(f"{C['SURCHARGE_PCT']} = {V['surcharge_pct']}")
    if area.prev:
        consts.append(f"{C['SHARE']} = {V['share']}")
    if area.dup_range:
        consts.append(f"{C['MAX_DAYS']} = {V['max_days']}")
    parts = [head + "\n".join(imports) + "\n\n" + "\n".join(consts) + "\n\n"]
    RULES_BODY_SEP = "\n\n"
    body_keys = ["unit_rate", f"base{area.base_variant}", f"surcharge{area.surcharge_variant}"]
    if area.prev:
        body_keys.append("handling")
    body_keys += ["quote", f"eligible{area.eligible_variant}"]
    if area.has_legacy:
        body_keys.append("legacy")
    if area.dup_range:
        body_keys.append("check_range")
    extra = {"range_check": f"    {F['check_range']}(days, 1, {C['MAX_DAYS']}, \"days\")\n" if area.dup_range else "",
             "handling_arg": f", {F['handling_fee']}({area.v})" if area.prev else ""}
    parts += [RULES_BODY_SEP + T(RULES_BODY[k], **V, **extra) for k in body_keys]
    text = "".join(parts).replace("\n\n\n\n", "\n\n\n")
    repo.add(f"{PACKAGE}/{a}/rules.py", text.rstrip("\n") + "\n", "source", f"{pkg}.rules")
    rid = lambda key: mid(rules_mod, F[key])
    repo.fn(rules_mod, F["unit_rate"], [])
    base_calls = core("validation:require_positive", "money:multiply") + [rid("unit_rate")]
    if area.base_variant == 2:
        base_calls += core("money:add")
    repo.fn(rules_mod, F["base_charge"], base_calls)
    if area.surcharge_variant == 1:
        repo.fn(rules_mod, F["surcharge"], core("validation:require_positive", "money:multiply") + [rid("base_charge")])
    else:
        repo.fn(rules_mod, F["surcharge"], core("validation:require_positive", "money:multiply", "money:percent_of") + [rid("base_charge")])
    quote_calls = core("money:add", "money:multiply", "money:apply_percent") + [rid("base_charge"), rid("surcharge")]
    if area.prev:
        repo.fn(rules_mod, F["handling_fee"], core("money:multiply") + [mid(f"{area.prev.name}.rules", area.prev.fn()["unit_rate"])])
        quote_calls.append(rid("handling_fee"))
    if area.dup_range:
        quote_calls.append(rid("check_range"))
        repo.fn(rules_mod, F["check_range"], [])
        repo.planted["duplicates"].append({
            "kind": "similar", "functions": [f"{PACKAGE}.core.validation:require_in_range", rid("check_range")],
            "note": "a copy of require_in_range with different error messages"})
    repo.fn(rules_mod, F["quote"], quote_calls)
    repo.fn(rules_mod, F["eligible"], [])
    if area.has_legacy:
        repo.fn(rules_mod, F["legacy_quote"], core("validation:require_positive", "money:multiply") + [rid("base_charge")])
        repo.planted["dead_code"]["functions"].append(rid("legacy_quote"))
    area.rate_constant = {"name": area.RATE, "value": area.rate, "module": f"{pkg}.rules", "read_by": [rid("unit_rate")]}

    # service
    svc_mod = f"{a}.service"
    svc = f"{area.E}Service"
    if area.dup_days:
        text = T(SERVICE, clock_import="from harborline.core.clock import parse_date", days_call=F["elapsed"],
                 elapsed_def=T(ELAPSED, **V), **V)
    else:
        text = T(SERVICE, clock_import="from harborline.core import clock", days_call="clock.days_between", elapsed_def="", **V)
    repo.add(f"{PACKAGE}/{a}/service.py", text, "source", f"{pkg}.service", classes=[svc])
    sid = lambda m: mid(svc_mod, f"{svc}.{m}")
    repo.fn(svc_mod, f"{svc}.__init__", core("registry:Registry.__init__"))
    repo.fn(svc_mod, f"{svc}.register", core("validation:require_nonempty", "validation:require_positive",
                                               "registry:Registry.next_id", "registry:Registry.store"))
    repo.fn(svc_mod, f"{svc}.find", core("registry:Registry.lookup"))
    repo.fn(svc_mod, f"{svc}.active", core("registry:Registry.all_items"))
    for m in ("begin", "finish", "retire"):
        repo.fn(svc_mod, f"{svc}.{m}", [sid(F["set_status"])])
    repo.fn(svc_mod, f"{svc}.{F['charge_for']}", [sid("find"), rid("eligible"), rid("quote")])
    if area.dup_days:
        repo.fn(svc_mod, F["elapsed"], core("clock:parse_date"))
        days_callee = mid(svc_mod, F["elapsed"])
        repo.planted["duplicates"].append({
            "kind": "identical", "functions": [f"{PACKAGE}.core.clock:days_between", days_callee],
            "note": "days_between copied into the service under a private name"})
    else:
        days_callee = f"{PACKAGE}.core.clock:days_between"
    repo.fn(svc_mod, f"{svc}.{F['charge_for_period']}", [days_callee, sid(F["charge_for"])] + core("validation:require_positive"))
    repo.fn(svc_mod, f"{svc}.{F['set_status']}", core("validation:require_one_of", "registry:Registry.store") + [sid("find")])
    repo.fn(svc_mod, F["demo_service"], [sid("__init__"), sid("register"), sid("begin")])

    # reports
    rep_mod = f"{a}.reports"
    status_import = f", {area.S_CLOSED}" if area.render_variant == 2 else ""
    if area.dup_table:
        render_def = T(RENDER[area.render_variant], table_fn=F["format_table"], **V)
        text = T(REPORTS, imports="from harborline.core import money\nfrom harborline.core.text import pad",
                 render_def=render_def, format_table_def=T(FORMAT_TABLE, **V), reports_status_import=status_import, **V)
    else:
        render_def = T(RENDER[area.render_variant], table_fn="text.render_table", **V)
        text = T(REPORTS, imports="from harborline.core import money, text", render_def=render_def, format_table_def="",
                 reports_status_import=status_import, **V)
    repo.add(f"{PACKAGE}/{a}/reports.py", text, "source", f"{pkg}.reports")
    pid = lambda key: mid(rep_mod, F[key])
    repo.fn(rep_mod, F["summary"], [sid("active"), rid("eligible"), sid(F["charge_for"])])
    repo.fn(rep_mod, F["totals"], [sid("active")])
    repo.fn(rep_mod, F["grand_total"], [pid("summary")] + core("money:add"))
    if area.dup_table:
        repo.fn(rep_mod, F["format_table"], core("text:pad"))
        table_callee = pid("format_table")
        repo.planted["duplicates"].append({
            "kind": "identical", "functions": [f"{PACKAGE}.core.text:render_table", table_callee],
            "note": "render_table copied into the reports module under a private name"})
    else:
        table_callee = f"{PACKAGE}.core.text:render_table"
    repo.fn(rep_mod, F["render"], [pid("summary"), pid("grand_total"), table_callee] + core("money:format_money")
            + ([sid("active")] if area.render_variant == 2 else []))

    if "exports" in slots:
        exp_mod = f"{a}.exports"
        repo.add(f"{PACKAGE}/{a}/exports.py", T(EXPORTS, **V), "source", f"{pkg}.exports")
        repo.fn(exp_mod, F["rows"], [sid("active")])
        repo.fn(exp_mod, F["csv"], [mid(exp_mod, F["rows"])])
        repo.fn(exp_mod, F["json"], [mid(exp_mod, F["rows"])])

    if "alerts" in slots:
        al_mod = f"{a}.alerts"
        repo.add(f"{PACKAGE}/{a}/alerts.py", T(ALERTS, alert_lines_def=T(ALERT_LINES[area.alert_variant], **V), **V),
                 "source", f"{pkg}.alerts")
        repo.fn(al_mod, F["overdue"], core("clock:days_between") + [sid("active")])
        repo.fn(al_mod, F["alert_lines"], core("clock:days_between", "money:format_money")
                + [mid(al_mod, F["overdue"]), sid(F["charge_for"]), mid(f"models.{a}", f"{area.E}.label")])
        repo.fn(al_mod, F["attention"], [sid("active"), rid("eligible")])

    if "history" in slots:
        hi_mod = f"{a}.history"
        hist = f"{area.E}History"
        status_import = area.S_CLOSED if area.transitions_variant == 2 else area.S_BUSY
        repo.add(f"{PACKAGE}/{a}/history.py", T(HISTORY, S_STATUS_IMPORT=status_import,
                                                 transitions_def=T(TRANSITIONS[area.transitions_variant], **V), **V),
                 "source", f"{pkg}.history", classes=[hist])
        repo.fn(hi_mod, f"{hist}.__init__", [])
        repo.fn(hi_mod, f"{hist}.record", core("validation:require_one_of", "clock:parse_date"))
        repo.fn(hi_mod, f"{hist}.{F['changes_for']}", [])
        repo.fn(hi_mod, f"{hist}.{F['last_change']}", [mid(hi_mod, f"{hist}.{F['changes_for']}")])
        repo.fn(hi_mod, F["transitions"], [mid(hi_mod, f"{hist}.{F['changes_for']}")] + core("clock:days_between"))

    if "audit" in slots:
        au_mod = f"{a}.audit"
        repo.add(f"{PACKAGE}/{a}/audit.py", T(AUDIT, **V), "source", f"{pkg}.audit")
        repo.fn(au_mod, F["audit"], [mid(f"{a}.alerts", F["overdue"]), mid(f"{a}.alerts", F["attention"]),
                                     mid(f"{a}.reports", F["totals"]), mid(f"models.{a}", f"{area.E}.label")])
        repo.fn(au_mod, F["audit_report"], [mid(au_mod, F["audit"])] + core("text:bullet_list"))


def _gen_cli(repo: Repo) -> None:
    lines = ['"""Command line: print the morning sheet for one area of the marina."""', "import argparse", ""]
    refs = []
    for a in repo.areas:
        F = a.fn()
        lines.append(f"from harborline.{a.name} import reports as {a.name}_reports")
        lines.append(f"from harborline.{a.name}.service import {F['demo_service']} as {a.name}_demo")
        refs += [mid(f"{a.name}.reports", F["render"]), mid(f"{a.name}.service", F["demo_service"])]
    lines += ["", "AREAS = {"]
    for a in repo.areas:
        lines.append(f'    "{a.name}": ({a.name}_demo, {a.name}_reports.{a.fn()["render"]}),')
    lines += ["}", "", "",
              "def available_areas() -> list[str]:",
              '    """The areas a sheet can be printed for."""',
              "    return sorted(AREAS)", "", "",
              "def sheet_for(area: str, days: int) -> str:",
              '    """The morning sheet for an area, priced for `days` days."""',
              "    try:",
              "        demo, render = AREAS[area]",
              "    except KeyError:",
              "        raise SystemExit(f\"unknown area {area!r}; choose from {', '.join(available_areas())}\") from None",
              "    return render(demo(), days)", "", "",
              "def main(argv=None) -> int:",
              '    ap = argparse.ArgumentParser(prog="harborline", description=__doc__)',
              '    ap.add_argument("area", help="one of " + ", ".join(available_areas()))',
              '    ap.add_argument("--days", type=int, default=1, help="days to price each record for")',
              "    a = ap.parse_args(argv)",
              "    print(sheet_for(a.area, a.days))",
              "    return 0", "", "",
              'if __name__ == "__main__":',
              "    raise SystemExit(main())", ""]
    repo.add(f"{PACKAGE}/cli.py", "\n".join(lines), "source", f"{PACKAGE}.cli", refs=refs + [mid("cli", "main")])
    repo.fn("cli", "available_areas", [])
    repo.fn("cli", "sheet_for", [mid("cli", "available_areas")])
    repo.fn("cli", "main", [mid("cli", "available_areas"), mid("cli", "sheet_for")])


def _gen_tests(repo: Repo, slots: tuple) -> None:
    repo.add("tests/__init__.py", "", "package", "tests")
    for name, (text, refs) in CORE_TESTS.items():
        repo.add(f"tests/{name}", text, "test", f"tests.{name[:-3]}", refs=_core_ids(refs))
    for area in repo.areas:
        _gen_area_test(repo, area, slots)
    areas = sorted(a.name for a in repo.areas)
    repo.add("tests/test_cli.py", T(CLI_TEST, areas=repr(areas), first=repo.areas[0].name), "test", "tests.test_cli",
             refs=[mid("cli", "available_areas"), mid("cli", "sheet_for"), mid("cli", "main")])


def _gen_area_test(repo: Repo, area: Area, slots: tuple) -> None:
    a, V, F, C = area.name, area.vars(), area.fn(), area.consts()
    tm, tx = 12.5, min(2.0, area.x_limit - 1)
    tm2 = 7.25
    small_m = 0.5
    base_expected = area.base(tm, tx)
    small_expected = area.base(small_m, tx)
    if area.surcharge_variant == 1:
        surcharge_entity, s_days = f"make(status={area.S_BUSY})", area.long_days + 2
        surcharge_expected = area.surcharge(tm, tx, True, s_days)
    else:
        over = area.x_limit + 3
        surcharge_entity, s_days = f"make({area.x}={over!r})", 3
        surcharge_expected = area.surcharge(tm, over, False, s_days)
    refs = [mid(f"{a}.rules", F[k]) for k in ("unit_rate", "base_charge", "surcharge", "quote", "eligible")]
    svc = f"{area.E}Service"
    sid = lambda m: mid(f"{a}.service", f"{svc}.{m}")
    refs += [sid(m) for m in ("__init__", "register", "find", "active", "begin", "finish", "retire", F["charge_for"], F["charge_for_period"])]
    refs += [mid(f"{a}.service", F["demo_service"]), mid(f"models.{a}", f"{area.E}.label"), f"tests.test_{a}:make"]
    refs += _core_ids(["money:add", "money:multiply"])
    refs += [mid(f"{a}.reports", F[k]) for k in ("summary", "totals", "grand_total", "render")]
    handling_test = ""
    if area.prev:
        handling_test = T(HANDLING_TEST, handling_expected=repr(area.handling(tm)), **V)
        refs.append(mid(f"{a}.rules", F["handling_fee"]))
    range_test = ""
    if area.dup_range:
        range_test = T(RANGE_TEST, **V)
        refs.append(mid(f"{a}.rules", F["check_range"]))
    extra_imports, extra_tests = [], []
    if "exports" in slots:
        extra_imports += ["import json", f"from harborline.{a} import exports"]
        extra_tests.append(T(EXPORTS_TEST, **V))
        refs += [mid(f"{a}.exports", F[k]) for k in ("rows", "csv", "json")]
    if "alerts" in slots:
        extra_imports += ["from harborline.core import clock", f"from harborline.{a} import alerts"]
        extra_tests.append(T(ALERTS_TEST, tm=repr(tm), tx=repr(tx), **V))
        refs += [mid(f"{a}.alerts", F[k]) for k in ("overdue", "alert_lines", "attention")] + _core_ids(["clock:add_days"])
    if "history" in slots:
        extra_imports.append(f"from harborline.{a} import history")
        extra_tests.append(T(HISTORY_TEST, last_step_suffix="(final)" if area.transitions_variant == 2 else "(long stay)", **V))
        hist = f"{area.E}History"
        refs += [mid(f"{a}.history", f"{hist}.{m}") for m in ("__init__", "record", F["changes_for"], F["last_change"])]
        refs.append(mid(f"{a}.history", F["transitions"]))
    if "audit" in slots:
        extra_imports.append(f"from harborline.{a} import audit")
        extra_tests.append(T(AUDIT_TEST, tm=repr(tm), tx=repr(tx), **V))
        refs += [mid(f"{a}.audit", F[k]) for k in ("audit", "audit_report")]
    text = T(AREA_TESTS, tm=repr(tm), tx=repr(tx), tm2=repr(tm2), small_m=repr(small_m),
             base_expected=repr(base_expected), small_expected=repr(small_expected),
             surcharge_entity=surcharge_entity, surcharge_days=str(s_days), surcharge_expected=repr(surcharge_expected),
             quote_short=repr(area.quote(tm, tx, False, 2)), quote_long=repr(area.quote(tm, tx, False, area.long_days + 3)),
             undiscounted_extra=f", rules.{F['handling_fee']}(make())" if area.prev else "",
             handling_test=handling_test, range_test=range_test,
             std_imports="\n".join(sorted({"import unittest"} | {s for s in extra_imports if s.startswith("import ")})),
             extra_imports="\n".join(sorted(s for s in extra_imports if not s.startswith("import "))) + "\n",
             extra_tests="".join(extra_tests), **V)
    repo.add(f"tests/test_{a}.py", text, "test", f"tests.test_{a}", refs=refs)


# ----------------------------------------------------------------------------- writing

def write(repo: Repo, out: Path) -> None:
    out = Path(out)
    if out.exists():
        raise SynthError(f"{out} already exists; remove it first")
    for rel, text in sorted(repo.files.items()):
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)


def tree_hash(root: Path) -> str:
    """sha256 over sorted relative posix paths and file contents, skipping .git, caches and any map."""
    h = hashlib.sha256()
    root = Path(root)
    paths = sorted(p for p in root.rglob("*") if p.is_file() and not (HASH_IGNORE & set(p.relative_to(root).parts))
                   and p.suffix != ".pyc")
    for p in paths:
        data = p.read_bytes()
        h.update(p.relative_to(root).as_posix().encode("utf-8") + b"\0" + str(len(data)).encode() + b"\0" + data)
    return h.hexdigest()


def manifest_for(repo: Repo, root: Path) -> dict:
    """The ground truth: modules, functions with line numbers and calls, references, the planted mess, counts."""
    lines = {}
    for module, path in repo.module_path.items():
        tree = ast.parse((root / path).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                lines[f"{module}:{node.name}"] = node.lineno
            elif isinstance(node, ast.ClassDef):
                if repo.module_kind.get(module) == "test":
                    repo.classes.setdefault(module, []).append(node.name)
                for m in node.body:
                    if isinstance(m, ast.FunctionDef):
                        lines[f"{module}:{node.name}.{m.name}"] = m.lineno
    functions = {}
    for fid, rec in sorted(repo.functions.items()):
        if fid not in lines:
            raise SynthError(f"manifest names {fid}, which the generated code does not define")
        functions[fid] = {"path": repo.module_path[rec["module"]], "line": lines[fid], "calls": rec["calls"]}
    for fid, line in sorted(lines.items()):                    # test functions: listed, with no call lists
        module = fid.split(":")[0]
        if repo.module_kind.get(module) == "test":
            functions[fid] = {"path": repo.module_path[module], "line": line}
    modules = {}
    for module in sorted(repo.module_path):
        kind = repo.module_kind.get(module, "package")
        modules[module] = {"path": repo.module_path[module], "kind": kind,
                           "functions": sorted(f.split(":")[1] for f in functions if functions[f]["path"] == repo.module_path[module]),
                           "classes": repo.classes.get(module, []),
                           "references": sorted(repo.module_refs.get(module, set()))}
    edges = sorted((f, c) for f, rec in functions.items() for c in rec.get("calls", []))
    src = [m for m in modules.values() if m["kind"] == "source"]
    tests = [m for m in modules.values() if m["kind"] == "test"]
    tok = lambda ms: sum(len((root / m["path"]).read_text(encoding="utf-8")) // 4 for m in ms)
    counts = {"source_modules": len(src), "package_modules": sum(1 for m in modules.values() if m["kind"] == "package"),
              "test_modules": len(tests),
              "functions": sum(1 for f, r in functions.items() if "calls" in r and "." not in f.split(":")[1]),
              "methods": sum(1 for f, r in functions.items() if "calls" in r and "." in f.split(":")[1]),
              "test_functions": sum(1 for r in functions.values() if "calls" not in r),
              "call_edges": len(edges),
              "source_lines": sum((root / m["path"]).read_text(encoding="utf-8").count("\n") for m in src),
              "code_tokens": tok(src), "test_tokens": tok(tests)}
    planted = json.loads(json.dumps(repo.planted))
    planted["dead_code"]["functions"] = sorted(planted["dead_code"]["functions"])
    planted["duplicates"] = sorted(planted["duplicates"], key=lambda d: d["functions"])
    return {"generator": "eval/gen_synth.py", "schema": 1, "seed": repo.seed, "size": repo.size, "params": repo.params,
            "domain": DOMAIN, "package": PACKAGE, "areas": [a.name for a in repo.areas],
            "rate_constants": [a.rate_constant for a in repo.areas],
            "test_cmd": TEST_CMD, "modules": modules, "functions": functions, "call_edges": edges,
            "planted": planted, "counts": counts}


# ----------------------------------------------------------------------------- verification

class _Resolver:
    """Static resolution of calls and references in the generated code, written without reference to the
    generator's spec. It knows: `from pkg.mod import name [as alias]`, module-level functions and classes,
    `self.method`, `self.attr.method` where attr was built in __init__, parameters annotated with a project
    class or `list[Class]`, locals assigned from a constructor or from a call whose return annotation is a
    project class, and loop variables over such lists. Anything else is left unresolved, and an unresolved
    attribute call to a name that is also a project function is reported as a suspect."""

    def __init__(self, root: Path, package: str):
        self.root, self.package = Path(root), package
        self.trees: dict[str, ast.Module] = {}
        self.paths: dict[str, str] = {}
        self.defs: dict[str, dict] = {}            # module -> {"functions": {qual: node}, "classes": {name: {methods, attrs}}}
        self.kind: dict[str, str] = {}
        for p in sorted(self.root.rglob("*.py")):
            rel = p.relative_to(self.root).as_posix()
            if HASH_IGNORE & set(rel.split("/")):
                continue
            parts = rel[:-3].split("/")
            if parts[-1] == "__init__":
                parts = parts[:-1]
            module = ".".join(parts)
            self.trees[module] = ast.parse(p.read_text(encoding="utf-8"))
            self.paths[module] = rel
            self.kind[module] = ("package" if rel.endswith("__init__.py") else
                                 "test" if parts[0] == "tests" or parts[-1].startswith("test_") else "source")
        for module, tree in self.trees.items():
            funcs, classes = {}, {}
            for node in tree.body:
                if isinstance(node, ast.FunctionDef):
                    funcs[node.name] = node
                elif isinstance(node, ast.ClassDef):
                    methods = {m.name: m for m in node.body if isinstance(m, ast.FunctionDef)}
                    classes[node.name] = {"methods": methods, "attrs": {}}
                    for m in methods.values():
                        funcs[f"{node.name}.{m.name}"] = m
            self.defs[module] = {"functions": funcs, "classes": classes}
        self.func_names = {q.split(".")[-1] for d in self.defs.values() for q in d["functions"]}
        self.scopes = {m: self._imports(m) for m in self.trees}
        for _ in range(2):                                          # attribute types set by `self.x = ...` in any method
            for module in self.trees:
                for cname, cls in self.defs[module]["classes"].items():
                    for method in cls["methods"].values():
                        for node in ast.walk(method):
                            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Attribute) \
                                    and isinstance(node.targets[0].value, ast.Name) and node.targets[0].value.id == "self":
                                t = self._type_of(node.value, module, {}, cname)
                                if t:
                                    cls["attrs"][node.targets[0].attr] = t

    def _imports(self, module: str) -> dict[str, tuple[str, str]]:
        """local name -> ("module", dotted) | ("function", id) | ("class", id)"""
        scope = {}
        for node in self.trees[module].body:
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == self.package:
                for alias in node.names:
                    target = f"{node.module}.{alias.name}"
                    local = alias.asname or alias.name
                    if target in self.trees:
                        scope[local] = ("module", target)
                    elif node.module in self.defs and alias.name in self.defs[node.module]["classes"]:
                        scope[local] = ("class", f"{node.module}:{alias.name}")
                    elif node.module in self.defs and alias.name in self.defs[node.module]["functions"]:
                        scope[local] = ("function", f"{node.module}:{alias.name}")
                    else:
                        scope[local] = ("constant", target)
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    scope[alias.asname or alias.name] = ("external", f"{node.module}.{alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    local = alias.asname or alias.name.split(".")[0]
                    scope[local] = ("module", alias.name) if alias.name in self.trees else ("external", alias.name)
        return scope

    def _class_of_annotation(self, ann, module: str) -> tuple[str, str | None] | None:
        """("class", id) for `Name`, ("list", id) for `list[Name]`, else None."""
        if ann is None:
            return None
        if isinstance(ann, ast.Name):
            local = self.scopes[module].get(ann.id)
            if local and local[0] == "class":
                return ("class", local[1])
            if ann.id in self.defs[module]["classes"]:
                return ("class", f"{module}:{ann.id}")
        if isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name) and ann.value.id == "list":
            inner = self._class_of_annotation(ann.slice, module)
            if inner and inner[0] == "class":
                return ("list", inner[1])
        return None

    def _return_type(self, fid: str):
        module, qual = fid.split(":")
        node = self.defs[module]["functions"].get(qual)
        return self._class_of_annotation(node.returns, module) if node else None

    def _callee(self, call: ast.Call, module: str, env: dict, cls: str | None) -> tuple[str | None, str | None]:
        """(resolved function id, unresolved attribute name) for one call."""
        f = call.func
        if isinstance(f, ast.Name):
            if f.id in env:
                return None, None
            if f.id in self.defs[module]["functions"] and "." not in f.id:
                return f"{module}:{f.id}", None
            local = self.scopes[module].get(f.id)
            if local and local[0] == "function":
                return local[1], None
            cid = local[1] if local and local[0] == "class" else (f"{module}:{f.id}" if f.id in self.defs[module]["classes"] else None)
            if cid:                                                  # a constructor call is a call to __init__, when there is one
                cmod, cname = cid.split(":")
                return (f"{cid}.__init__" if "__init__" in self.defs[cmod]["classes"][cname]["methods"] else None), None
            return None, None
        if isinstance(f, ast.Attribute):
            base = f.value
            if isinstance(base, ast.Name):
                local = self.scopes[module].get(base.id)
                if base.id not in env and local and local[0] == "module":
                    target = local[1]
                    if f.attr in self.defs.get(target, {}).get("functions", {}):
                        return f"{target}:{f.attr}", None
                    if f.attr in self.defs.get(target, {}).get("classes", {}):      # module.Class(...) constructs
                        init = "__init__" in self.defs[target]["classes"][f.attr]["methods"]
                        return (f"{target}:{f.attr}.__init__" if init else None), None
                    return None, None
                if base.id not in env and local and local[0] == "external":
                    return None, None
            t = self._type_of(base, module, env, cls)
            if t and t[0] == "class":
                cmod, cname = t[1].split(":")
                if f.attr in self.defs[cmod]["classes"][cname]["methods"]:
                    return f"{cmod}:{cname}.{f.attr}", None
                return None, f.attr
            return None, f.attr
        return None, None

    def _type_of(self, expr, module: str, env: dict, cls: str | None):
        if isinstance(expr, ast.Name):
            if expr.id == "self" and cls:
                return ("class", f"{module}:{cls}")
            return env.get(expr.id)
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name) and expr.value.id == "self" and cls:
            attr = self.defs[module]["classes"][cls]["attrs"].get(expr.attr)
            return attr
        if isinstance(expr, ast.Call):
            if isinstance(expr.func, ast.Name) and expr.func.id not in env:
                local = self.scopes[module].get(expr.func.id)
                if local and local[0] == "class":
                    return ("class", local[1])
                if expr.func.id in self.defs[module]["classes"]:
                    return ("class", f"{module}:{expr.func.id}")
            if isinstance(expr.func, ast.Attribute) and isinstance(expr.func.value, ast.Name) and expr.func.value.id not in env:
                local = self.scopes[module].get(expr.func.value.id)
                if local and local[0] == "module" and expr.func.attr in self.defs.get(local[1], {}).get("classes", {}):
                    return ("class", f"{local[1]}:{expr.func.attr}")
            fid, _ = self._callee(expr, module, env, cls)
            return self._return_type(fid) if fid else None
        if isinstance(expr, ast.Subscript):
            t = self._type_of(expr.value, module, env, cls)
            return ("class", t[1]) if t and t[0] == "list" else None
        return None

    def analyse_function(self, module: str, qual: str) -> tuple[set[str], set[str], set[str]]:
        """(calls, references, suspects) inside one function or method."""
        node = self.defs[module]["functions"][qual]
        cls = qual.split(".")[0] if "." in qual else None
        env: dict[str, tuple] = {}
        for arg in node.args.args + node.args.kwonlyargs:
            t = self._class_of_annotation(arg.annotation, module)
            if t:
                env[arg.arg] = t
        return self._walk(node.body, module, env, cls)

    def _walk(self, stmts, module: str, env: dict, cls: str | None) -> tuple[set[str], set[str], set[str]]:
        calls, refs, suspects = set(), set(), set()
        bound = {n.id for s in stmts for n in ast.walk(s) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        # a first pass assigns types to locals and loop variables, in source order
        for s in stmts:
            for n in ast.walk(s):
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                    t = self._type_of(n.value, module, env, cls)
                    if t:
                        env[n.targets[0].id] = t
                elif isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, ast.Name):
                    t = self._type_of(n.iter, module, env, cls)
                    if t and t[0] == "list":
                        env[n.target.id] = ("class", t[1])
        for s in stmts:
            for n in ast.walk(s):
                if isinstance(n, ast.Call):
                    fid, attr = self._callee(n, module, env, cls)
                    if fid:
                        calls.add(fid)
                    elif attr in self.func_names and attr not in ("__init__",):
                        base = n.func.value
                        if not (isinstance(base, ast.Name) and base.id == "self" and attr.startswith("assert")):
                            suspects.add(f"{module}: .{attr}()")
                elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in bound and n.id not in env:
                    local = self.scopes[module].get(n.id)
                    if local and local[0] == "function":
                        refs.add(local[1])
                    elif n.id in self.defs[module]["functions"] and "." not in n.id:
                        refs.add(f"{module}:{n.id}")
                elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and isinstance(n.value, ast.Name):
                    local = self.scopes[module].get(n.value.id)
                    if n.value.id not in env and local and local[0] == "module" \
                            and n.attr in self.defs.get(local[1], {}).get("functions", {}):
                        refs.add(f"{local[1]}:{n.attr}")
                    elif n.value.id == "self" and cls and n.attr in self.defs[module]["classes"][cls]["methods"]:
                        refs.add(f"{module}:{cls}.{n.attr}")
        return calls, refs | calls, suspects

    def analyse_module(self, module: str) -> tuple[dict[str, set[str]], set[str], set[str]]:
        """(calls per function, every project function referenced by the module, suspects)"""
        per_fn, refs, suspects = {}, set(), set()
        for qual in self.defs[module]["functions"]:
            c, r, s = self.analyse_function(module, qual)
            per_fn[qual] = c
            refs |= r
            suspects |= s
        top = [s for s in self.trees[module].body if not isinstance(s, (ast.FunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom))]
        c, r, s = self._walk(top, module, {}, None)
        refs |= r
        suspects |= s
        return per_fn, refs, suspects


def verify_manifest(root: Path, manifest: dict) -> list[str]:
    """Every way the manifest could disagree with the code at `root`. Empty means it is accurate."""
    problems: list[str] = []
    res = _Resolver(root, manifest["package"])
    modules = manifest["modules"]
    if set(res.trees) != set(modules):
        problems.append(f"module set differs: only in code {sorted(set(res.trees) - set(modules))}, "
                        f"only in manifest {sorted(set(modules) - set(res.trees))}")
        return problems
    functions = manifest["functions"]
    all_refs: dict[str, set[str]] = {}
    for module, rec in modules.items():
        if res.paths[module] != rec["path"] or res.kind[module] != rec["kind"]:
            problems.append(f"{module}: path/kind {res.paths[module]}/{res.kind[module]} vs manifest {rec['path']}/{rec['kind']}")
        code_fns = sorted(res.defs[module]["functions"])
        if code_fns != rec["functions"]:
            problems.append(f"{module}: functions in code {code_fns} vs manifest {rec['functions']}")
        if sorted(res.defs[module]["classes"]) != sorted(rec["classes"]):
            problems.append(f"{module}: classes {sorted(res.defs[module]['classes'])} vs manifest {rec['classes']}")
        per_fn, refs, suspects = res.analyse_module(module)
        all_refs[module] = refs
        for s in sorted(suspects):
            problems.append(f"unresolved call that may be a project function: {s}")
        if refs != set(rec["references"]):
            problems.append(f"{module}: references in code {sorted(refs)} vs manifest {sorted(rec['references'])}")
        for qual, calls in per_fn.items():
            fid = f"{module}:{qual}"
            if fid not in functions:
                problems.append(f"{fid} is defined but not in the manifest's functions")
                continue
            if "calls" in functions[fid] and calls != set(functions[fid]["calls"]):
                problems.append(f"{fid}: calls in code {sorted(calls)} vs manifest {sorted(functions[fid]['calls'])}")
            if ("calls" in functions[fid]) != (rec["kind"] != "test"):
                problems.append(f"{fid}: calls are recorded for source functions only")
            node = res.defs[module]["functions"][qual]
            if node.lineno != functions[fid]["line"]:
                problems.append(f"{fid}: defined at line {node.lineno}, manifest says {functions[fid]['line']}")
    for fid in functions:
        module = fid.split(":")[0]
        if module not in res.defs or fid.split(":")[1] not in res.defs[module]["functions"]:
            problems.append(f"{fid} is in the manifest but not defined")
    edges = sorted((f, c) for f, rec in functions.items() for c in rec.get("calls", []))
    if edges != [tuple(e) for e in manifest["call_edges"]]:
        problems.append("call_edges does not equal the edges listed under functions")
    for f, c in edges:
        if c not in functions:
            problems.append(f"edge {f} -> {c} points at an unknown function")

    # planted mess
    planted = manifest["planted"]
    referenced = set().union(*all_refs.values()) if all_refs else set()
    dead = set(planted["dead_code"]["functions"])
    for fid in sorted(dead):
        if fid not in functions:
            problems.append(f"dead code {fid} is not a known function")
        elif fid in referenced:
            problems.append(f"dead code {fid} is referenced somewhere")
    for module in planted["dead_code"]["modules"]:
        importers = [m for m, tree in res.trees.items() if any(
            isinstance(n, ast.ImportFrom) and n.module and (n.module == module or (n.module == module.rsplit(".", 1)[0]
            and any(a.name == module.rsplit(".", 1)[1] for a in n.names))) for n in ast.walk(tree))]
        if importers:
            problems.append(f"dead module {module} is imported by {importers}")
        for fid in functions:
            if fid.startswith(module + ":") and fid not in dead:
                problems.append(f"{fid} is in the dead module but not listed as dead code")
    live_unreferenced = sorted(f for f in functions if f not in referenced and f not in dead
                               and modules[f.split(":")[0]]["kind"] != "test"
                               and not f.split(":")[1].split(".")[-1].startswith("__"))
    if live_unreferenced:
        problems.append(f"functions nothing references that are not listed as dead code: {live_unreferenced}")
    for dup in planted["duplicates"]:
        bodies = []
        for fid in dup["functions"]:
            module, qual = fid.split(":")
            node = res.defs.get(module, {}).get("functions", {}).get(qual)
            if node is None:
                problems.append(f"duplicate {fid} is not defined")
                break
            body = node.body[1:] if ast.get_docstring(node) else node.body
            bodies.append(ast.dump(ast.Module(body=body, type_ignores=[])))
        if len(bodies) == 2:
            same = bodies[0] == bodies[1]
            if dup["kind"] == "identical" and not same:
                problems.append(f"duplicate pair {dup['functions']} is not identical")
            if dup["kind"] == "similar" and same:
                problems.append(f"duplicate pair {dup['functions']} is identical, not merely similar")
    pocket = planted["naming_pocket"]
    for module in pocket["modules"]:
        for qual in res.defs[module]["functions"]:
            name = qual.split(".")[-1]
            if "_" in name.lstrip("_") and not name.startswith("__"):
                problems.append(f"{module}:{qual} is snake_case inside the camelCase pocket")
    for module in res.defs:
        if module in pocket["modules"] or res.kind[module] == "test":
            continue
        for qual in res.defs[module]["functions"]:
            if any(c.isupper() for c in qual.split(".")[-1]):
                problems.append(f"{module}:{qual} has upper-case letters outside the pocket")
    for fid in pocket["functions"]:
        if fid not in functions or not any(c.isupper() for c in fid.split(":")[1].split(".")[-1]):
            problems.append(f"pocket function {fid} is missing or not camelCase")
    return problems


# ----------------------------------------------------------------------------- orchestration

def generate(size: str, out: Path, seed: int = DEFAULT_SEED, manifest_path: Path | None = None) -> dict:
    """Write the repository to `out`, verify its manifest, write the manifest next to it. Returns the manifest."""
    repo = build(seed, size)
    write(repo, out)
    manifest = manifest_for(repo, Path(out))
    problems = verify_manifest(Path(out), manifest)
    if problems:
        raise SynthError("manifest does not match the generated code:\n  " + "\n  ".join(problems[:40]))
    manifest["tree_hash"] = tree_hash(out)
    path = Path(manifest_path) if manifest_path else Path(out).parent / f"{Path(out).name}.manifest.json"
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)
        f.write("\n")
    return manifest


def load_pins() -> dict:
    path = EVAL / "synth.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def record(sizes=tuple(SIZES), seed: int = DEFAULT_SEED) -> dict:
    """Generate each size into a temporary folder and pin its hash and counts in synth.json and SYNTH.md."""
    pins = {"seed": seed, "generator": "eval/gen_synth.py", "domain": DOMAIN, "package": PACKAGE, "sizes": {}}
    for size in sizes:
        with tempfile.TemporaryDirectory(prefix="synth-") as tmp:
            m = generate(size, Path(tmp) / f"synth-{size}", seed)
            pins["sizes"][size] = {"params": m["params"], "tree_hash": m["tree_hash"], "areas": m["areas"],
                                   "counts": m["counts"], "naming_pocket": m["planted"]["naming_pocket"]["area"]}
    with open(EVAL / "synth.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(pins, f, indent=1, sort_keys=True)
        f.write("\n")
    with open(EVAL / "SYNTH.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(render_synth_md(pins))
    return pins


def render_synth_md(pins: dict) -> str:
    rows = []
    for size, rec in pins["sizes"].items():
        c = rec["counts"]
        rows.append(f"| `synth-{size}` | {rec['params']['areas']} | {rec['params']['modules_per_area']} | {c['source_modules']} | "
                    f"{c['functions']} + {c['methods']} | {c['call_edges']} | {c['source_lines']:,} | {c['code_tokens']:,} | "
                    f"{c['test_modules']} | `{rec['tree_hash']}` |")
    return f"""# Synthetic seed repositories

Generated by `eval/gen_synth.py` from seed {pins['seed']}: **{pins['domain']}**. The same seed and size produce
byte-identical files, so these repositories are pinned by a hash of their tree rather than a commit.
`synth.json` is the machine-readable copy of this table; `python eval/gen_synth.py verify` regenerates every
size and fails if a hash differs. The repositories themselves live in `eval/cache/`, not in git.

Each area of work gets one data class and the first *k* of `rules`, `service`, `reports`, `exports`, `alerts`,
`history`, `audit`. The seven core modules, `cli.py` and the models are shared. Counts exclude `__init__.py`
files. "Code tokens" is `len(text) // 4` over the source modules.

| Repo | Areas | Modules per area | Source modules | Functions + methods | Call edges | Source lines | Code tokens | Test modules | Tree hash (sha256) |
|---|---|---|---|---|---|---|---|---|---|
{chr(10).join(rows)}

## Planted mess

Recorded under `planted` in each `eval/cache/synth-<size>.manifest.json`, and checked against an AST walk of
the output every time a repository is generated:

- **Duplicates.** `core.text.render_table` copied into one area's `reports.py` as `_format_table`;
  `core.clock.days_between` copied into one area's `service.py` as `_elapsed_days` (both identical modulo
  the name); `core.validation.require_in_range` copied into one area's `rules.py` as `_check_range` with
  different messages (a near copy). All three copies are called, so they are not dead.
- **Dead code.** `core.clock.weeks_between`, `core.ids._checksum_v1`, `core.text.wrap_legacy`, the whole of
  `core/compat.py`, and `legacy_quote_<entity>` in every fourth area's rules. Nothing calls or imports
  them, tests included; every other function is referenced somewhere.
- **Naming pocket.** One area (`{'`, `'.join(f"{s}: {r['naming_pocket']}" for s, r in pins['sizes'].items())}`)
  has camelCase function and method names; the rest of the package is snake_case.

## Ground truth

The manifest records every module (path, kind, functions, classes, references), every function and method
(file, line, the project functions it calls), the call edges, the planted mess above, and the rate constant
of each area with the function that reads it. The orientation tasks in `tasks/synth-*/` are derived from it
by `python eval/gen_synth.py tasks`.
"""


def verify(sizes=None, seed: int | None = None) -> list[str]:
    """Regenerate each pinned size and compare its tree hash with synth.json. Returns the mismatches."""
    pins = load_pins()
    if not pins:
        return ["eval/synth.json does not exist; run `gen_synth.py record` first"]
    seed = pins["seed"] if seed is None else seed
    problems = []
    for size in sizes or pins["sizes"]:
        want = pins["sizes"][size]["tree_hash"]
        with tempfile.TemporaryDirectory(prefix="synth-") as tmp:
            got = generate(size, Path(tmp) / f"synth-{size}", seed)["tree_hash"]
        if got != want:
            problems.append(f"synth-{size}: regenerated tree hash {got} differs from the pinned {want}")
    return problems


def ensure(name: str, spec: dict, cache: Path) -> Path:
    """The generated repository for an eval repos.json entry, at cache/<name>, regenerated whenever its tree
    hash does not match the pin. Raises if the fresh generation does not match either."""
    gen = spec["generated"]
    out = Path(cache) / name
    if out.exists() and tree_hash(out) == gen["tree_hash"]:
        return out
    if out.exists():
        shutil.rmtree(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    manifest = generate(gen["size"], out, gen.get("seed", DEFAULT_SEED))
    if manifest["tree_hash"] != gen["tree_hash"]:
        shutil.rmtree(out, ignore_errors=True)
        raise SynthError(f"{name}: generated tree hash {manifest['tree_hash']} does not match the pinned {gen['tree_hash']}; "
                         "the generator changed, so re-pin with `python eval/gen_synth.py record` on purpose")
    return out


# ----------------------------------------------------------------------------- tasks

def _path_re(path: str) -> str:
    parts = path.split("/")
    return "[/\\\\]".join(re.escape(p) for p in parts[:-1]) + "[/\\\\]" + re.escape(parts[-1])


def derive_tasks(manifest: dict, repo_name: str) -> list[dict]:
    """Orientation tasks whose answers are exact facts of the manifest, in the tinyshop task format."""
    rng = random.Random(f"{manifest['seed']}:{manifest['size']}:tasks")
    areas = manifest["areas"]
    pocket = manifest["planted"]["naming_pocket"]["area"]
    functions, modules = manifest["functions"], manifest["modules"]
    candidates = [a for a in areas if a != pocket] or areas
    area = rng.choice(candidates)
    rules_mod = f"{PACKAGE}.{area}.rules"
    quote = next(f for f in modules[rules_mod]["functions"] if f.startswith("quote_"))
    quote_id = f"{rules_mod}:{quote}"
    caller_paths = sorted({functions[f]["path"] for f, rec in functions.items()
                           if quote_id in rec.get("calls", []) and functions[f]["path"] != modules[rules_mod]["path"]})
    area_paths = sorted(m["path"] for name, m in modules.items()
                        if name.startswith(f"{PACKAGE}.{area}.") and m["kind"] == "source")
    non_callers = [p for p in area_paths if p not in caller_paths and p != modules[rules_mod]["path"]]
    tasks = []
    tasks.append({
        "id": "orient-quote-callers", "repo": repo_name, "kind": "orientation",
        "prompt": f"Do not change any files. In this repository, which source files (not test files) contain a call to the "
                  f"function `{quote}`, not counting the file that defines it? Answer with the file paths, one per line, and nothing else.",
        "scoring": {"type": "key_facts", "facts":
                    [{"name": f"{p} calls it", "any_of": [_path_re(p)]} for p in caller_paths]
                    + [{"name": f"does not list {p}", "must_not": [_path_re(p)]} for p in non_callers[:2]]
                    + [{"name": "does not list cli.py", "must_not": [_path_re(f"{PACKAGE}/cli.py")]}]},
        "reference_answer": "\n".join(caller_paths)})

    rate = next(r for r in manifest["rate_constants"] if r["module"] == rules_mod)
    reader = rate["read_by"][0].split(":")[1]
    others = [f for f in modules[rules_mod]["functions"] if f != reader][:2]
    tasks.append({
        "id": "orient-rate-constant", "repo": repo_name, "kind": "orientation",
        "prompt": f"Do not change any files. In the `{area}` area of this package: what is the value of the rate constant "
                  f"`{rate['name']}`, which file defines it, and which single function reads that constant directly? "
                  f"Answer in three short lines: value, file, function.",
        "scoring": {"type": "key_facts", "facts": [
            {"name": f"value is {rate['value']}", "any_of": [r"\b" + re.escape(f"{rate['value']:g}") + r"\b"]},
            {"name": "defined in rules.py", "any_of": [_path_re(modules[rules_mod]["path"])]},
            {"name": f"read by {reader}", "any_of": [r"\b" + re.escape(reader) + r"\b"]},
        ] + [{"name": f"does not name {o}", "must_not": [r"\b" + re.escape(o) + r"\b"]} for o in others]},
        "reference_answer": f"{rate['value']:g}\n{modules[rules_mod]['path']}\n{reader}"})

    svc_mod = f"{PACKAGE}.{area}.service"
    svc_fns = modules[svc_mod]["functions"]
    foreign = next(f for f in modules[f"{PACKAGE}.{area}.reports"]["functions"] if f.startswith("render"))
    tasks.append({
        "id": "orient-service-interface", "repo": repo_name, "kind": "orientation",
        "prompt": f"Do not change any files. List the names of every function and method defined in `{modules[svc_mod]['path']}` "
                  f"(include private ones and `__init__`, as bare names without the class). One name per line, nothing else.",
        "scoring": {"type": "key_facts", "facts":
                    [{"name": f"lists {f.split('.')[-1]}", "any_of": [r"\b" + re.escape(f.split(".")[-1]) + r"\b"]} for f in svc_fns]
                    + [{"name": f"does not list {foreign}", "must_not": [r"\b" + re.escape(foreign) + r"\b"]}]},
        "reference_answer": "\n".join(f.split(".")[-1] for f in svc_fns)})

    dup = next(d for d in manifest["planted"]["duplicates"] if d["kind"] == "identical"
               and d["functions"][0].endswith("render_table"))
    copy_id = dup["functions"][1]
    copy_mod, copy_fn = copy_id.split(":")
    other_reports = [modules[m]["path"] for m in modules if m.endswith(".reports") and m != copy_mod][:2]
    tasks.append({
        "id": "orient-duplicate-table", "repo": repo_name, "kind": "orientation",
        "prompt": f"Do not change any files. The function `render_table` in `{PACKAGE}/core/text.py` has an exact structural copy "
                  f"somewhere else in the package under a different name. Which function is the copy, and which file is it in? "
                  f"Answer in two lines: function name, file path.",
        "scoring": {"type": "key_facts", "facts": [
            {"name": f"names {copy_fn}", "any_of": [r"\b" + re.escape(copy_fn) + r"\b"]},
            {"name": f"in {modules[copy_mod]['path']}", "any_of": [_path_re(modules[copy_mod]["path"])]},
        ] + [{"name": f"does not name {p}", "must_not": [_path_re(p)]} for p in other_reports]},
        "reference_answer": f"{copy_fn}\n{modules[copy_mod]['path']}"})

    dead = manifest["planted"]["dead_code"]
    dead_names = sorted({f.split(":")[1] for f in dead["functions"]})
    live_example = quote
    tasks.append({
        "id": "orient-dead-code", "repo": repo_name, "kind": "orientation",
        "prompt": "Do not change any files. Which functions in the `harborline` package are never called or referenced from anywhere "
                  "in the repository, tests included? List their names, one per line (a bare function name is enough), and "
                  "nothing else. Do not list test functions, `__init__` methods or `main`.",
        "scoring": {"type": "key_facts", "facts":
                    [{"name": f"lists {n}", "any_of": [r"\b" + re.escape(n) + r"\b"]} for n in dead_names]
                    + [{"name": f"does not list {live_example}", "must_not": [r"\b" + re.escape(live_example) + r"\b"]},
                       {"name": "does not list render_table", "must_not": [r"\brender_table\b"]}]},
        "reference_answer": "\n".join(dead_names)})

    pocket_fn = next(f for f in manifest["planted"]["naming_pocket"]["functions"] if "." not in f.split(":")[1]).split(":")[1]
    other_area = next(a for a in areas if a != pocket)
    tasks.append({
        "id": "orient-naming-pocket", "repo": repo_name, "kind": "orientation",
        "prompt": "Do not change any files. The package is written in snake_case, but one area's subpackage does not follow that "
                  "convention. Which subpackage is it (give its folder path), what convention does it use, and name one of its "
                  "functions. Answer in three short lines.",
        "scoring": {"type": "key_facts", "facts": [
            {"name": f"names {PACKAGE}/{pocket}", "any_of": [re.escape(PACKAGE) + "[/\\\\.]" + re.escape(pocket) + r"\b"]},
            {"name": "says camelCase", "any_of": [r"camel\s*-?\s*case", r"\bcamelCase\b", r"\bmixedCase\b", r"lowerCamel"]},
            {"name": "names one of its functions", "any_of": [r"\b" + re.escape(f.split(":")[1].split(".")[-1]) + r"\b"
                                                             for f in manifest["planted"]["naming_pocket"]["functions"]]},
            {"name": f"does not blame {other_area}", "must_not": [re.escape(PACKAGE) + "[/\\\\.]" + re.escape(other_area) + r"\b"]},
        ]},
        "reference_answer": f"{PACKAGE}/{pocket}\ncamelCase\n{pocket_fn}"})
    return tasks


def write_tasks(size: str, manifest: dict, tasks_dir: Path | None = None) -> list[Path]:
    name = f"synth-{size}"
    folder = Path(tasks_dir) if tasks_dir else EVAL / "tasks" / name
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for task in derive_tasks(manifest, name):
        path = folder / f"{task['id']}.json"
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(task, f, indent=2)
            f.write("\n")
        written.append(path)
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("generate", help="write one repository and its manifest")
    p.add_argument("--size", choices=sorted(SIZES), required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--force", action="store_true", help="replace an existing output folder")
    p = sub.add_parser("record", help="generate every size and pin the tree hashes in synth.json and SYNTH.md")
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p = sub.add_parser("verify", help="regenerate every pinned size and fail if a hash differs")
    p.add_argument("sizes", nargs="*")
    sub.add_parser("tasks", help="derive the orientation tasks for every pinned size into eval/tasks/synth-<size>/")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "generate":
            seed = a.seed if a.seed is not None else load_pins().get("seed", DEFAULT_SEED)
            out = Path(a.out)
            if a.force and out.exists():
                shutil.rmtree(out)
            m = generate(a.size, out, seed)
            c = m["counts"]
            print(f"synth-{a.size}: {c['source_modules']} source modules, {c['functions']} functions and {c['methods']} methods, "
                  f"{c['call_edges']} call edges, {c['code_tokens']:,} code tokens; tree hash {m['tree_hash']}")
            print(f"manifest verified; written next to {out}")
        elif a.cmd == "record":
            pins = record(seed=a.seed)
            for size, rec in pins["sizes"].items():
                print(f"synth-{size}: {rec['tree_hash']}")
            print("pinned in eval/synth.json and eval/SYNTH.md")
        elif a.cmd == "verify":
            problems = verify(a.sizes or None)
            print("\n".join(problems) if problems else "every pinned size regenerates to its recorded tree hash")
            return 1 if problems else 0
        else:
            pins = load_pins()
            for size in pins["sizes"]:
                with tempfile.TemporaryDirectory(prefix="synth-") as tmp:
                    m = generate(size, Path(tmp) / f"synth-{size}", pins["seed"])
                for path in write_tasks(size, m):
                    print(path.relative_to(EVAL.parent).as_posix())
    except SynthError as e:
        raise SystemExit(f"error: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
