"""Tolerant CSV reading shared by every loader.

Real files arrive from Excel, vendors and other teams, so headers are matched
leniently: a UTF-8 byte-order mark is dropped, case/spacing/hyphens are ignored
and a short list of common synonyms is accepted (``ytm`` -> ``yield``, ``Coupon``
-> ``coupon_rate`` ...). Values are never guessed: a synonym only renames a
column; every value is still validated by the caller, which reports ``file:line``.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

BOND_ALIASES = {
    "bond_id": ("id", "isin", "bond", "security", "security_id", "instrument", "instrument_id"),
    "face_value": ("face", "par", "par_value", "notional", "face_amount"),
    "coupon_rate": ("coupon", "coupon_decimal", "rate"),
    "frequency": ("freq", "coupon_frequency", "payment_frequency", "coupon_freq"),
    "issue_date": ("issue", "issue_dt", "dated_date", "issuance_date"),
    "maturity_date": ("maturity", "maturity_dt", "mat_date"),
    "day_count": ("daycount", "day_count_convention", "dcc", "dcf", "day_count_basis"),
    "business_day": ("business_day_convention", "bdc", "roll_convention", "bus_day"),
    "redemption": ("redemption_price", "redemption_value", "redemption_pct"),
    "yield_frequency": ("yield_freq", "yield_compounding", "compounding"),
    "coupon_basis": ("coupon_calc",),
    "discount_on": ("discounting", "discount_dates"),
}
QUOTE_ALIASES = {
    "bond_id": BOND_ALIASES["bond_id"],
    "settlement_date": ("settlement", "settle_date", "settle", "settle_dt", "value_date"),
    "yield": ("ytm", "yield_to_maturity", "yld", "yield_decimal"),
    "clean_price": ("price", "clean", "clean_px", "px"),
}
CURVE_ALIASES = {
    "tenor_years": ("tenor", "years", "maturity", "t", "tenor_yrs", "term"),
    "zero_rate": ("zero", "rate", "zero_rate_decimal", "spot_rate", "zero_yield"),
}
DEMAND_ALIASES = {
    "bond_id": BOND_ALIASES["bond_id"],
    "price": ("px", "clean_price", "bid_price"),
    "quantity": ("qty", "volume", "units", "order_quantity", "size"),
}


def _norm(header: str) -> str:
    return re.sub(r"[\s\-]+", "_", header.replace("\ufeff", "").strip().lower())


def read_rows(path: str | Path, aliases: dict[str, tuple[str, ...]]) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """Return (canonical column names present, [(line_no, row), ...]).

    Rows are dicts keyed by canonical column name. Unknown columns are kept under
    their normalised name. Two headers that map to the same canonical column
    (e.g. both ``ytm`` and ``yield``) raise instead of silently picking one.
    """
    lookup = {}
    for canonical, synonyms in aliases.items():
        lookup[canonical] = canonical
        for s in synonyms:
            lookup.setdefault(_norm(s), canonical)

    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        try:
            raw_header = next(reader)
        except StopIteration:
            raise ValueError(f"{path}: file is empty") from None
        header: list[str] = []
        for h in raw_header:
            n = _norm(h)
            header.append(lookup.get(n, n))
        dupes = sorted({h for h in header if h and header.count(h) > 1})
        if dupes:
            raise ValueError(f"{path}: column(s) {dupes} appear more than once (after matching synonyms)")
        rows: list[tuple[int, dict[str, str]]] = []
        for line_no, rec in enumerate(reader, start=2):
            if not any(c.strip() for c in rec):
                continue                       # skip blank lines
            if len(rec) > len(header) and any(c.strip() for c in rec[len(header):]):
                raise ValueError(f"{path}:{line_no}: {len(rec)} values but the header has {len(header)} columns")
            rows.append((line_no, {h: (rec[i] if i < len(rec) else "") for i, h in enumerate(header)}))
    return header, rows
