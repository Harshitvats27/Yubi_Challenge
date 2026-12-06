"""Day-count conventions: how much of a year lies between two dates.

Every price, accrued-interest and yield number in the engine depends on this
module, so each convention follows its published definition exactly
(ISDA 2006 Definitions, Section 4.16, and ICMA Rule 251).
"""

from __future__ import annotations

from datetime import date
from enum import Enum


class DayCount(str, Enum):
    THIRTY_360 = "30/360"          # 30/360 Bond Basis (ISDA 4.16(f)), US corporates
    THIRTY_E_360 = "30E/360"       # Eurobond basis (ISDA 4.16(g))
    ACT_360 = "ACT/360"            # money markets, many floaters
    ACT_365F = "ACT/365F"          # Indian corporate bonds, GBP markets
    ACT_ACT_ISDA = "ACT/ACT-ISDA"  # splits the period by calendar year
    ACT_ACT_ICMA = "ACT/ACT-ICMA"  # US Treasuries, most govt bonds; needs a reference period

    @classmethod
    def parse(cls, text: str) -> "DayCount":
        key = (text.strip().upper().replace("ACTUAL", "ACT").replace("(", "").replace(")", "")
               .replace(" ", "").replace("_", "-").replace("FIXED", "F"))
        aliases = {
            "30/360": cls.THIRTY_360, "30/360US": cls.THIRTY_360, "BONDBASIS": cls.THIRTY_360,
            "30E/360": cls.THIRTY_E_360, "EUROBOND": cls.THIRTY_E_360,
            "ACT/360": cls.ACT_360, "A/360": cls.ACT_360,
            "ACT/365": cls.ACT_365F, "ACT/365F": cls.ACT_365F, "A/365F": cls.ACT_365F,
            "ACT/ACT": cls.ACT_ACT_ICMA, "ACT/ACT-ICMA": cls.ACT_ACT_ICMA, "ACT/ACTICMA": cls.ACT_ACT_ICMA,
            "ACT/ACT-ISMA": cls.ACT_ACT_ICMA, "ACT/ACTISMA": cls.ACT_ACT_ICMA, "ACT/ACT-BOND": cls.ACT_ACT_ICMA,
            "30/360-BOND": cls.THIRTY_360, "30/360BOND": cls.THIRTY_360, "ACT/ACTBOND": cls.ACT_ACT_ICMA,
            "30E/360-ICMA": cls.THIRTY_E_360, "30E/360ICMA": cls.THIRTY_E_360, "30/360E": cls.THIRTY_E_360,
            "ACT/365-F": cls.ACT_365F, "ACT/365FIXED": cls.ACT_365F,
            "ACT/ACT-ISDA": cls.ACT_ACT_ISDA, "ACT/ACTISDA": cls.ACT_ACT_ISDA,
        }
        if key not in aliases:
            raise ValueError(f"Unknown day-count convention: {text!r}")
        return aliases[key]


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _thirty_360(start: date, end: date, european: bool) -> float:
    d1, d2 = start.day, end.day
    if european:
        d1 = min(d1, 30)
        d2 = min(d2, 30)
    else:
        if d1 == 31:
            d1 = 30
        if d2 == 31 and d1 == 30:
            d2 = 30
    days = 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)
    return days / 360.0


def _act_act_isda(start: date, end: date) -> float:
    if start.year == end.year:
        return (end - start).days / (366.0 if _is_leap(start.year) else 365.0)
    first = (date(start.year + 1, 1, 1) - start).days / (366.0 if _is_leap(start.year) else 365.0)
    last = (end - date(end.year, 1, 1)).days / (366.0 if _is_leap(end.year) else 365.0)
    return first + (end.year - start.year - 1) + last


def year_fraction(
    start: date,
    end: date,
    convention: DayCount,
    *,
    ref_start: date | None = None,
    ref_end: date | None = None,
    frequency: int | None = None,
) -> float:
    """Fraction of a year between ``start`` and ``end`` (end exclusive).

    ACT/ACT-ICMA measures time against a coupon period, so it needs the
    period it sits inside (``ref_start``..``ref_end``) and the coupon
    ``frequency``. All other conventions ignore those arguments.
    """
    if end < start:
        raise ValueError(f"end {end} is before start {start}")
    if start == end:
        return 0.0

    if convention is DayCount.THIRTY_360:
        return _thirty_360(start, end, european=False)
    if convention is DayCount.THIRTY_E_360:
        return _thirty_360(start, end, european=True)
    if convention is DayCount.ACT_360:
        return (end - start).days / 360.0
    if convention is DayCount.ACT_365F:
        return (end - start).days / 365.0
    if convention is DayCount.ACT_ACT_ISDA:
        return _act_act_isda(start, end)
    if convention is DayCount.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None or not frequency:
            raise ValueError("ACT/ACT-ICMA needs ref_start, ref_end and frequency")
        if ref_end <= ref_start:
            raise ValueError("reference period must have positive length")
        return (end - start).days / (frequency * (ref_end - ref_start).days)
    raise ValueError(f"Unsupported convention {convention}")
