"""Risk measures: how sensitive the price is to the yield.

"Price elasticity" in the problem statement is answered three ways:

- Modified duration  D  = -(1/P) dP/dy        % price change per 1.00 change in yield
- Convexity          C  =  (1/P) d2P/dy2      curvature; corrects duration for big moves
- DV01                  = D * P * 0.0001      price change for a 1 basis-point move
- Yield elasticity   E  = (dP/P) / (dy/y) = -D * y   the textbook economic definition

All derivatives are analytic (exact), not finite-difference bumps. The
tests check them against bumps to prove the formulas.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from .instrument import Bond
from .pricer import PricingContext, _check_yield, build_context


@dataclass(frozen=True)
class RiskResult:
    dirty_price: float
    macaulay_duration: float    # years
    modified_duration: float    # years
    convexity: float            # years^2
    dv01: float                 # price change per 100 face for -1bp (positive number)
    yield_elasticity: float     # dimensionless


def risk_from_context(ctx: PricingContext, y: float) -> RiskResult:
    _check_yield(y, ctx.frequency)
    f = ctx.frequency
    base = 1 + y / f
    log_base = math.log1p(y / f)
    pv, w_time, w_conv = [], [], []
    for a, t in zip(ctx.amounts, ctx.times):
        df = math.exp(-t * log_base)
        v = a * df
        pv.append(v)
        w_time.append(v * t / f)                       # time in years, PV-weighted
        w_conv.append(v * t * (t + 1) / (f * f))
    p = math.fsum(pv)
    mac = math.fsum(w_time) / p
    mod = mac / base
    conv = math.fsum(w_conv) / (p * base * base)
    return RiskResult(p, mac, mod, conv, mod * p * 1e-4, -mod * y)


def risk(bond: Bond, settlement: date, ytm: float) -> RiskResult:
    return risk_from_context(build_context(bond, settlement), ytm)
