"""Price elasticity of demand from observed (price, quantity) points.

Two estimates per bond: arc elasticities between neighbouring price levels
(midpoint formula) and a constant-elasticity fit Q = A * P^e by least squares
on logs. Chained with the yield elasticity of price, it gives the elasticity
of demand with respect to yield: dlnQ/dlny = (dlnQ/dlnP) * (dlnP/dlny).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from .csvio import DEMAND_ALIASES, read_rows
from .risk import RiskResult


@dataclass(frozen=True)
class DemandFit:
    bond_id: str
    n: int
    elasticity: float
    scale: float
    r2: float
    arcs: tuple[tuple[float, float, float], ...]

    @property
    def kind(self) -> str:
        e = abs(self.elasticity)
        return "unit" if math.isclose(e, 1.0, abs_tol=1e-9) else "elastic" if e > 1 else "inelastic"

    def demand_at(self, price: float) -> float:
        return self.scale * price ** self.elasticity


def load_demand(path: str | Path) -> dict[str, list[tuple[float, float]]]:
    header, rows = read_rows(path, DEMAND_ALIASES)
    missing = [c for c in ("bond_id", "price", "quantity") if c not in header]
    if missing:
        raise ValueError(f"{path}: missing columns {missing}")
    out: dict[str, list[tuple[float, float]]] = {}
    for n, r in rows:
        try:
            out.setdefault(r["bond_id"].strip(), []).append((float(r["price"]), float(r["quantity"])))
        except (KeyError, AttributeError, TypeError, ValueError) as exc:
            raise ValueError(f"{path}:{n}: need bond_id, numeric price and quantity ({exc})") from exc
    return out


def fit_demand(bond_id: str, pts: list[tuple[float, float]]) -> DemandFit:
    if len(pts) < 2:
        raise ValueError(f"{bond_id}: need at least 2 (price, quantity) points, got {len(pts)}")
    if any(not (math.isfinite(p) and math.isfinite(q) and p > 0 and q > 0) for p, q in pts):
        raise ValueError(f"{bond_id}: prices and quantities must be positive and finite")
    pts = sorted(pts)
    if len({p for p, _ in pts}) < len(pts):
        raise ValueError(f"{bond_id}: duplicate price levels")
    xs, ys = [math.log(p) for p, _ in pts], [math.log(q) for _, q in pts]
    mx, my = math.fsum(xs) / len(xs), math.fsum(ys) / len(ys)
    sxx = math.fsum((x - mx) ** 2 for x in xs)
    sxy = math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys))
    syy = math.fsum((y - my) ** 2 for y in ys)
    e = sxy / sxx
    r2 = 1.0 if syy == 0 else sxy * sxy / (sxx * syy)
    arcs = tuple(
        (p1, p2, ((q2 - q1) / (q1 + q2)) / ((p2 - p1) / (p1 + p2)))
        for (p1, q1), (p2, q2) in zip(pts, pts[1:])
    )
    return DemandFit(bond_id, len(pts), e, math.exp(my - e * mx), r2, arcs)


def fit_all(data: dict[str, list[tuple[float, float]]]) -> dict[str, DemandFit]:
    return {k: fit_demand(k, v) for k, v in data.items()}


def yield_demand_elasticity(fit: DemandFit, risk: RiskResult) -> float:
    return fit.elasticity * risk.yield_elasticity
