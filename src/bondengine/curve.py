"""Market data: a zero curve and Z-spread pricing.

The curve holds continuously compounded zero rates by tenor in years, linearly
interpolated and flat beyond the ends. A bond's cash flows use the same times
as the yield engine, so a flat curve reproduces a yield price exactly.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .csvio import CURVE_ALIASES, read_rows
from .instrument import Bond
from .pricer import PricingContext, build_context
from .quotes import Quote, check_settlement, value


@dataclass(frozen=True)
class ZeroCurve:
    tenors: tuple[float, ...]
    rates: tuple[float, ...]

    def __post_init__(self) -> None:
        if not self.tenors or len(self.tenors) != len(self.rates):
            raise ValueError("curve needs the same non-zero number of tenors and rates")
        if not all(math.isfinite(x) for x in self.tenors + self.rates):
            raise ValueError("curve tenors and rates must be finite")
        if self.tenors[0] <= 0 or any(b <= a for a, b in zip(self.tenors, self.tenors[1:])):
            raise ValueError("curve tenors must be positive and strictly increasing")

    def rate(self, t: float) -> float:
        ts, rs = self.tenors, self.rates
        if t <= ts[0]:
            return rs[0]
        if t >= ts[-1]:
            return rs[-1]
        i = bisect_right(ts, t)
        return rs[i - 1] + (t - ts[i - 1]) / (ts[i] - ts[i - 1]) * (rs[i] - rs[i - 1])


def load_curve(path: str | Path) -> ZeroCurve:
    header, parsed = read_rows(path, CURVE_ALIASES)
    missing = [c for c in ("tenor_years", "zero_rate") if c not in header]
    if missing:
        raise ValueError(f"{path}: missing columns {missing}")
    rows = []
    for n, r in parsed:
        try:
            rows.append((float(r["tenor_years"]), float(r["zero_rate"])))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{path}:{n}: need numeric tenor_years and zero_rate ({exc})") from exc
    rows.sort()
    try:
        return ZeroCurve(tuple(r[0] for r in rows), tuple(r[1] for r in rows))
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def _years(ctx: PricingContext) -> list[float]:
    return [t / ctx.frequency for t in ctx.times]


def _df(curve: ZeroCurve, t: float, s: float) -> float:
    try:
        return math.exp(-(curve.rate(t) + s) * t)
    except OverflowError:
        return math.inf


def dirty_on_curve(ctx: PricingContext, curve: ZeroCurve, spread: float = 0.0) -> float:
    return math.fsum(a * _df(curve, t, spread) for a, t in zip(ctx.amounts, _years(ctx)))


def solve_spread(ctx: PricingContext, curve: ZeroCurve, target_dirty: float, tol: float = 1e-12) -> float:
    if not math.isfinite(target_dirty) or target_dirty <= 0:
        raise ValueError(f"dirty price must be positive and finite, got {target_dirty}")
    ts = _years(ctx)
    if max(ts) == 0:
        raise ValueError("no time left to discount; spread is undefined")

    def f(s: float) -> float:
        return dirty_on_curve(ctx, curve, s) - target_dirty

    lo, hi = -1.0, 1.0
    while f(lo) < 0:
        lo *= 2
        if lo < -64:
            raise ValueError(f"price {target_dirty} too high to bracket a spread")
    while f(hi) > 0:
        hi *= 2
        if hi > 64:
            raise ValueError(f"price {target_dirty} too low to bracket a spread")
    s = 0.0 if lo < 0 < hi else (lo + hi) / 2
    for _ in range(200):
        d = f(s)
        if abs(d) <= tol:
            return s
        lo, hi = (s, hi) if d > 0 else (lo, s)
        slope = -math.fsum(a * t * _df(curve, t, s) for a, t in zip(ctx.amounts, ts))
        c = s - d / slope if slope < 0 else math.nan
        s = c if lo < c < hi else (lo + hi) / 2
        if hi - lo < 1e-16:
            return s
    raise ValueError("spread solve did not converge")


@dataclass(frozen=True)
class SpreadRow:
    bond_id: str
    settlement: date
    market_clean: float
    curve_clean: float
    zspread_bp: float

    @property
    def rich_cheap(self) -> float:
        return self.market_clean - self.curve_clean


def zspread_table(bonds: dict[str, Bond], quotes: list[Quote], curve: ZeroCurve, strict: bool = False) -> list[SpreadRow]:
    out = []
    for q in quotes:
        if q.bond_id not in bonds:
            raise ValueError(f"quote for unknown bond {q.bond_id!r}")
        b = bonds[q.bond_id]
        v = value(b, q, strict)
        ctx = build_context(b, q.settlement)
        s = solve_spread(ctx, curve, v.dirty_price)
        out.append(SpreadRow(b.bond_id, q.settlement, v.clean_price,
                             dirty_on_curve(ctx, curve) - ctx.accrued, s * 1e4))
    return out
