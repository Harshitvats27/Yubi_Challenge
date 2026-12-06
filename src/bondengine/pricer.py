"""Price from yield: dirty price, accrued interest, clean price.

Street convention (the way market quotes are computed):

    dirty = sum_k CF_k / (1 + y/g) ** (g * T_k)

where T_k is the time from settlement to cash flow k in years: the year
fraction of settlement to the first payment, plus the year fractions of
each following period, all in the bond's own day count (QuantLib's
convention). By default T_k runs to the business-day-adjusted payment date,
because that is when cash moves; discount_on="SCHEDULED" uses coupon dates.
g is the yield compounding frequency (default: the coupon frequency).

All prices are quoted per 100 of face value, like real bond markets.
Sums use math.fsum (exactly rounded), so the result does not depend on
the number or order of cash flows.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from datetime import date

from .calendar import get_calendar
from .daycount import year_fraction
from .instrument import Bond
from .schedule import CashFlow, coupon_dates, future_cash_flows


@dataclass(frozen=True)
class PricingContext:
    """Everything about (bond, settlement) that does not depend on the yield.

    Built once, then reused by price, solver and risk, so a yield solve
    does not regenerate the schedule on every iteration.
    """

    bond: Bond
    settlement: date
    frequency: int                 # yield compounding periods per year
    times: tuple[float, ...]       # discount exponents, in compounding periods
    amounts: tuple[float, ...]     # cash flow per 100 face
    accrued: float                 # per 100 face
    w: float                       # fraction of current period remaining, in (0, 1]


def _accrued(bond: Bond, settlement: date, current: CashFlow | None,
             ref_start: date, ref_end: date) -> float:
    """Share of the current coupon earned so far, linear in the bond's day-count time.

    current.amount already carries any stub pro-rating, so this works for
    stubs and regular periods alike, and accrued equals the full coupon at
    the period end (no jump in the clean price).
    """
    if current is None or settlement <= current.accrual_start:
        return 0.0
    kw = dict(ref_start=ref_start, ref_end=ref_end, frequency=bond.frequency)
    full = year_fraction(current.accrual_start, current.accrual_end, bond.day_count, **kw)
    part = year_fraction(current.accrual_start, settlement, bond.day_count, **kw)
    return current.amount * part / full


@lru_cache(maxsize=65_536)
def _legs(bond: Bond) -> tuple[date, tuple[date, ...], tuple[date, ...], tuple[float, ...]]:
    notional, sched = coupon_dates(bond)
    cal = get_calendar(bond.calendar)
    on_pay = bond.discount_on == "PAYMENT"
    pays: list[date] = []
    steps: list[float] = []
    pd_, pp = notional, None
    for d in sched:
        p = cal.adjust(d, bond.business_day) if on_pay else d
        if pp is None:
            steps.append(0.0)
        else:
            p = max(p, pp)
            steps.append(year_fraction(pp, p, bond.day_count, ref_start=pd_, ref_end=d, frequency=bond.frequency))
        pays.append(p)
        pd_, pp = d, p
    return notional, sched, tuple(pays), tuple(steps)


def build_context(bond: Bond, settlement: date) -> PricingContext:
    if not bond.issue_date <= settlement < bond.maturity_date:
        raise ValueError(f"settlement {settlement} must be in [{bond.issue_date}, {bond.maturity_date})")

    notional, sched, pays, steps = _legs(bond)
    i = bisect_right(sched, settlement)
    prev, nxt = (sched[i - 1] if i else notional), sched[i]
    kw = dict(ref_start=prev, ref_end=nxt, frequency=bond.frequency)
    w = year_fraction(settlement, nxt, bond.day_count, **kw) / year_fraction(prev, nxt, bond.day_count, **kw)

    g = bond.compounding
    t = year_fraction(settlement, max(pays[i], settlement), bond.day_count, **kw)
    expo = {nxt: g * t}
    for m in range(i + 1, len(sched)):
        t += steps[m]
        expo[sched[m]] = g * t

    flows = future_cash_flows(bond, settlement)
    scale = 100.0 / bond.face_value
    by_date: dict[date, float] = {}
    for cf in flows:
        by_date[cf.accrual_end] = by_date.get(cf.accrual_end, 0.0) + cf.amount * scale
    pay_dates = sorted(by_date)
    times = tuple(expo[d] for d in pay_dates)
    amounts = tuple(by_date[d] for d in pay_dates)

    current = next((cf for cf in flows if cf.kind == "coupon"), None)
    if current is not None and not (current.accrual_start <= settlement < current.accrual_end):
        current = None
    accrued = _accrued(bond, settlement, current, prev, nxt) * scale

    return PricingContext(bond, settlement, g, times, amounts, accrued, w)


def _check_yield(y: float, f: int) -> None:
    if not math.isfinite(y):
        raise ValueError(f"yield must be finite, got {y}")
    if 1 + y / f <= 0:
        raise ValueError(f"yield {y} is at or below -frequency ({-f}); price is undefined")


def _discount(base_log: float, t: float) -> float:
    """(1 + y/f) ** -t, returning inf instead of raising on overflow."""
    try:
        return math.exp(-t * base_log)
    except OverflowError:
        return math.inf


def dirty_from_context(ctx: PricingContext, y: float) -> float:
    _check_yield(y, ctx.frequency)
    base_log = math.log1p(y / ctx.frequency)
    return math.fsum(a * _discount(base_log, t) for a, t in zip(ctx.amounts, ctx.times))


@dataclass(frozen=True)
class PriceResult:
    bond_id: str
    settlement: date
    yield_to_maturity: float
    dirty_price: float     # per 100 face
    clean_price: float     # per 100 face
    accrued: float         # per 100 face

    def dirty_amount(self, face_value: float) -> float:
        return self.dirty_price * face_value / 100.0


def price_from_yield(bond: Bond, settlement: date, ytm: float) -> PriceResult:
    ctx = build_context(bond, settlement)
    dirty = dirty_from_context(ctx, ytm)
    return PriceResult(bond.bond_id, settlement, ytm, dirty, dirty - ctx.accrued, ctx.accrued)


def accrued_interest(bond: Bond, settlement: date) -> float:
    """Accrued interest per 100 face."""
    return build_context(bond, settlement).accrued
