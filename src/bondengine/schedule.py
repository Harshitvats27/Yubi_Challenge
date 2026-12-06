"""Cash-flow schedule generation.

Coupon dates are generated BACKWARD from maturity, because maturity is the
one date every term sheet fixes. If the issue date does not fall on that
grid, the first period is a short "stub" and its coupon is pro-rated.

Each date is computed directly from maturity (maturity - k * step months)
rather than by stepping from the previous date. Stepping drifts: 31 Aug
-> 28 Feb -> 28 Aug loses the month-end. Anchoring to maturity does not.

Accrual dates stay unadjusted (market standard for fixed-rate bonds); only
the payment date is rolled to a business day.

Schedules are immutable (tuples of frozen dataclasses) and cached per Bond,
so pricing, accrued interest and risk on the same bond share one schedule.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from functools import lru_cache

from .calendar import get_calendar
from .daycount import DayCount, year_fraction
from .instrument import Bond


@dataclass(frozen=True)
class CashFlow:
    accrual_start: date   # unadjusted
    accrual_end: date     # unadjusted, the scheduled coupon date
    payment_date: date    # business-day adjusted
    amount: float
    kind: str             # "coupon" or "principal"
    accrual_fraction: float  # year fraction of the accrual period
    is_stub: bool = False


_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_CACHE_SIZE = 65_536


def days_in_month(year: int, month: int) -> int:
    # calendar.monthrange also computes a weekday we don't need; this is ~4x faster
    if month == 2 and year % 4 == 0 and (year % 100 != 0 or year % 400 == 0):
        return 29
    return _DAYS[month - 1]


def _is_month_end(d: date) -> bool:
    return d.day == days_in_month(d.year, d.month)


def add_months(d: date, months: int, end_of_month: bool = False) -> date:
    """Shift ``d`` by ``months`` (may be negative), clamping to month length.

    With ``end_of_month`` set and ``d`` on a month end, the result is also
    a month end (30 Jun - 4 months -> 28/29 Feb, and 28 Feb + 6 -> 31 Aug).
    """
    total = d.year * 12 + (d.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    last = days_in_month(year, month)
    if end_of_month and _is_month_end(d):
        return date(year, month, last)
    return date(year, month, min(d.day, last))


@lru_cache(maxsize=_CACHE_SIZE)
def coupon_dates(bond: Bond) -> tuple[date, tuple[date, ...]]:
    """Return (notional start of the first period, unadjusted coupon dates).

    The notional start equals the issue date for a regular first period and
    falls before it for a short stub.
    """
    step = 12 // bond.frequency
    eom = _is_month_end(bond.maturity_date)
    dates: list[date] = []
    k = 0
    while True:
        d = add_months(bond.maturity_date, -k * step, end_of_month=eom)
        if d <= bond.issue_date:
            return d, tuple(reversed(dates))
        dates.append(d)
        k += 1


def _period_fraction(bond: Bond, start: date, end: date, ref_start: date, ref_end: date) -> float:
    return year_fraction(start, end, bond.day_count,
                         ref_start=ref_start, ref_end=ref_end, frequency=bond.frequency)


@lru_cache(maxsize=_CACHE_SIZE)
def generate_schedule(bond: Bond) -> tuple[CashFlow, ...]:
    """All future cash flows of the bond from issue, in date order."""
    cal = get_calendar(bond.calendar)
    notional_start, dates = coupon_dates(bond)
    flows: list[CashFlow] = []

    prev = bond.issue_date
    prev_notional = notional_start
    for i, end in enumerate(dates):
        is_stub = i == 0 and prev != prev_notional
        frac = _period_fraction(bond, prev, end, prev_notional, end)

        if bond.is_zero_coupon:
            amount = 0.0
        elif bond.fixed_coupon:
            # FIXED basis: regular periods pay exactly C/f; a stub pays its share of a full period.
            if is_stub:
                regular_frac = _period_fraction(bond, prev_notional, end, prev_notional, end)
                amount = bond.coupon_amount * frac / regular_frac
            else:
                amount = bond.coupon_amount
        else:
            # ACCRUAL basis: coupon = face * rate * year fraction.
            amount = bond.face_value * bond.coupon_rate * frac

        pay = cal.adjust(end, bond.business_day)
        if amount > 0:
            flows.append(CashFlow(prev, end, pay, amount, "coupon", frac, is_stub))
        prev = end
        prev_notional = end

    maturity_pay = cal.adjust(bond.maturity_date, bond.business_day)
    flows.append(CashFlow(bond.maturity_date, bond.maturity_date, maturity_pay,
                          bond.redemption_amount, "principal", 0.0, False))
    return tuple(flows)


def coupon_period_containing(bond: Bond, settlement: date) -> tuple[date, date]:
    """(previous coupon date, next coupon date) around ``settlement``.

    Used for accrued interest. If settlement falls exactly on a coupon date,
    that date counts as the start of the new period (accrued = 0).
    """
    if not bond.issue_date <= settlement < bond.maturity_date:
        raise ValueError(f"settlement {settlement} outside [{bond.issue_date}, {bond.maturity_date})")
    notional_start, dates = coupon_dates(bond)
    i = bisect_right(dates, settlement)          # first coupon date strictly after settlement
    return (dates[i - 1] if i > 0 else notional_start), dates[i]


def future_cash_flows(bond: Bond, settlement: date) -> list[CashFlow]:
    """Cash flows strictly after settlement (what a buyer on that date receives)."""
    return [cf for cf in generate_schedule(bond) if cf.accrual_end > settlement]
