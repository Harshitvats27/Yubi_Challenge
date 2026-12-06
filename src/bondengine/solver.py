"""Yield from price: safeguarded Newton-Raphson.

Price is strictly decreasing in yield (every cash flow is positive and
every discount time is positive), so for any positive target price there
is exactly one yield. We exploit that:

1. Bracket the root: find lo, hi with price(lo) > target > price(hi).
2. Take Newton steps using the analytic derivative (fast, quadratic).
3. If a Newton step leaves the bracket or stalls, bisect instead.
   Bisection halves the bracket every step, so convergence is guaranteed.

Fixed tolerances and a fixed iteration cap make the result deterministic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from .instrument import Bond
from .pricer import PricingContext, build_context, dirty_from_context

PRICE_TOL = 1e-12     # per 100 face
YIELD_TOL = 1e-15
MAX_ITER = 200


class YieldSolveError(RuntimeError):
    pass


@dataclass(frozen=True)
class SolveResult:
    ytm: float
    iterations: int
    newton_steps: int
    bisection_steps: int


def _price_and_slope(ctx: PricingContext, y: float) -> tuple[float, float]:
    f = ctx.frequency
    base = 1 + y / f
    log_base = math.log1p(y / f)
    pv_terms, slope_terms = [], []
    for a, t in zip(ctx.amounts, ctx.times):
        try:
            df = math.exp(-t * log_base)
        except OverflowError:
            return math.inf, -math.inf
        pv_terms.append(a * df)
        slope_terms.append(-a * t / f * df / base)
    return math.fsum(pv_terms), math.fsum(slope_terms)


def solve_yield(ctx: PricingContext, target_dirty: float, guess: float | None = None) -> SolveResult:
    if not math.isfinite(target_dirty) or target_dirty <= 0:
        raise ValueError(f"dirty price must be positive and finite, got {target_dirty}")
    f = ctx.frequency
    if max(ctx.times) == 0:
        # e.g. 30/360 settling on the 30th with the last payment on the 31st:
        # the convention counts zero days, so price does not depend on yield.
        raise YieldSolveError("no time left to discount under this day count; yield is undefined")

    # --- bracket -------------------------------------------------------
    hi = 1.0
    while dirty_from_context(ctx, hi) > target_dirty:
        hi *= 2
        if hi > 1e6:
            raise YieldSolveError(f"price {target_dirty} too low to bracket a yield")
    lo = 0.0
    step = 0.5
    while dirty_from_context(ctx, lo) < target_dirty:
        lo = -f + (lo + f) * step      # approach -f geometrically, never reaching it
        if lo + f < 1e-12:
            raise YieldSolveError(f"price {target_dirty} too high to bracket a yield")

    y = guess if guess is not None and lo < guess < hi else (lo + hi) / 2
    newton = bisect = 0
    for i in range(1, MAX_ITER + 1):
        p, slope = _price_and_slope(ctx, y)
        diff = p - target_dirty
        if abs(diff) <= PRICE_TOL:
            return SolveResult(y, i, newton, bisect)
        # tighten bracket (price decreasing in yield)
        if diff > 0:
            lo = y
        else:
            hi = y
        candidate = y - diff / slope if slope < 0 and math.isfinite(slope) else math.nan
        if lo < candidate < hi:
            y_next, newton = candidate, newton + 1
        else:
            y_next, bisect = (lo + hi) / 2, bisect + 1
        if abs(y_next - y) <= YIELD_TOL * max(1.0, abs(y)):
            return SolveResult(y_next, i, newton, bisect)
        y = y_next
    raise YieldSolveError(f"no convergence in {MAX_ITER} iterations (last y={y})")


def yield_from_price(bond: Bond, settlement: date, clean_price: float,
                     guess: float | None = None) -> float:
    """Yield to maturity from a clean price quoted per 100 face."""
    if not math.isfinite(clean_price) or clean_price <= 0:
        raise ValueError(f"clean price must be positive and finite, got {clean_price}")
    ctx = build_context(bond, settlement)
    if guess is None:
        guess = bond.coupon_rate
    return solve_yield(ctx, clean_price + ctx.accrued, guess).ytm
