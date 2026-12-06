"""Read term sheets from CSV. Every row is validated; errors name the row."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from .calendar import BusinessDayConvention
from .csvio import BOND_ALIASES, read_rows
from .daycount import DayCount
from .instrument import Bond

FREQUENCY_WORDS = {"ANNUAL": 1, "YEARLY": 1, "SEMIANNUAL": 2, "SEMI-ANNUAL": 2, "HALFYEARLY": 2,
                   "QUARTERLY": 4, "MONTHLY": 12}

REQUIRED_COLUMNS = ("bond_id", "face_value", "coupon_rate", "frequency",
                    "issue_date", "maturity_date", "day_count")


def _frequency(text: str) -> int:
    t = text.strip().upper().replace(" ", "").replace("_", "")
    if t in FREQUENCY_WORDS:
        return FREQUENCY_WORDS[t]
    return int(float(t)) if float(t).is_integer() else int(t)


def _date(text: str, field: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise ValueError(f"{field} must be an ISO date YYYY-MM-DD, got {text!r}") from None


def _bond_from_row(row: dict[str, str]) -> Bond:
    def opt(key: str, default: str) -> str:
        value = (row.get(key) or "").strip()
        return value or default

    return Bond(
        bond_id=row["bond_id"].strip(),
        face_value=float(row["face_value"]),
        coupon_rate=float(row["coupon_rate"]),
        frequency=_frequency(row["frequency"]),
        issue_date=_date(row["issue_date"], "issue_date"),
        maturity_date=_date(row["maturity_date"], "maturity_date"),
        day_count=DayCount.parse(row["day_count"]),
        business_day=BusinessDayConvention.parse(opt("business_day", "FOLLOWING")),
        calendar=opt("calendar", "WEEKENDS_ONLY").upper(),
        redemption=float(opt("redemption", "100")),
        yield_frequency=_frequency(opt("yield_frequency", "")) if opt("yield_frequency", "") else None,
        coupon_basis=opt("coupon_basis", "AUTO").upper(),
        discount_on=opt("discount_on", "PAYMENT").upper(),
    )


def load_bonds(path: str | Path) -> list[Bond]:
    header, rows = read_rows(path, BOND_ALIASES)
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        raise ValueError(f"{path}: missing columns {missing}")
    bonds: list[Bond] = []
    for line_no, row in rows:
        try:
            bonds.append(_bond_from_row(row))
        except (ValueError, KeyError) as exc:
            raise ValueError(f"{path}:{line_no}: {exc}") from exc
    ids = [b.bond_id for b in bonds]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"{path}: duplicate bond_id(s) {dupes}")
    return bonds
