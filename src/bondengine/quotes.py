"""Price a list of market quotes: each quote gives EITHER a yield OR a clean price."""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .calendar import get_calendar
from .csvio import QUOTE_ALIASES, read_rows
from .instrument import Bond
from .pricer import build_context, dirty_from_context
from .risk import RiskResult, risk_from_context
from .solver import solve_yield


@dataclass(frozen=True)
class Quote:
    bond_id: str
    settlement: date
    ytm: float | None
    clean_price: float | None


@dataclass(frozen=True)
class Valuation:
    bond_id: str
    settlement: date
    input_kind: str          # "yield" or "price"
    ytm: float
    clean_price: float
    dirty_price: float
    accrued: float
    risk: RiskResult


def load_quotes(path: str | Path) -> list[Quote]:
    header, rows = read_rows(path, QUOTE_ALIASES)
    missing = [c for c in ("bond_id", "settlement_date") if c not in header]
    if missing or not ({"yield", "clean_price"} & set(header)):
        raise ValueError(f"{path}: missing columns {missing or ['yield and/or clean_price']}")
    quotes = []
    for line_no, row in rows:
        y = (row.get("yield") or "").strip()
        p = (row.get("clean_price") or "").strip()
        if bool(y) == bool(p):
            raise ValueError(f"{path}:{line_no}: give exactly one of yield or clean_price")
        try:
            quotes.append(Quote(row["bond_id"].strip(), date.fromisoformat(row["settlement_date"].strip()),
                                float(y) if y else None, float(p) if p else None))
        except (KeyError, ValueError) as exc:
            raise ValueError(f"{path}:{line_no}: {exc}") from exc
    return quotes


def check_settlement(bond: Bond, settlement: date, strict: bool = False) -> None:
    if not get_calendar(bond.calendar).is_business_day(settlement):
        msg = f"{bond.bond_id}: settlement {settlement} is not a business day in {bond.calendar}"
        if strict:
            raise ValueError(msg)
        warnings.warn(msg, stacklevel=3)


def value(bond: Bond, quote: Quote, strict: bool = False) -> Valuation:
    check_settlement(bond, quote.settlement, strict)
    ctx = build_context(bond, quote.settlement)
    if quote.ytm is not None:
        y, kind = quote.ytm, "yield"
        dirty = dirty_from_context(ctx, y)
    else:
        if not math.isfinite(quote.clean_price) or quote.clean_price <= 0:
            raise ValueError(f"{quote.bond_id}: clean price must be positive, got {quote.clean_price}")
        dirty = quote.clean_price + ctx.accrued
        y, kind = solve_yield(ctx, dirty, guess=bond.coupon_rate).ytm, "price"
    r = risk_from_context(ctx, y)
    return Valuation(bond.bond_id, quote.settlement, kind, y, dirty - ctx.accrued, dirty, ctx.accrued, r)


def value_batch(bonds: dict[str, Bond], quotes: list[Quote], strict: bool = False) -> list[Valuation]:
    """Same results as ``value`` for each quote, computed with the vectorized engine."""
    import numpy as np

    from .batch import BatchBook
    from .risk import RiskResult

    for q in quotes:
        if q.bond_id not in bonds:
            raise ValueError(f"quote for unknown bond {q.bond_id!r}")
        if q.clean_price is not None and (not math.isfinite(q.clean_price) or q.clean_price <= 0):
            raise ValueError(f"{q.bond_id}: clean price must be positive, got {q.clean_price}")
    for q in quotes:
        check_settlement(bonds[q.bond_id], q.settlement, strict)
    contexts = [build_context(bonds[q.bond_id], q.settlement) for q in quotes]
    ys = np.array([q.ytm if q.ytm is not None else np.nan for q in quotes])

    by_price = [i for i, q in enumerate(quotes) if q.ytm is None]
    if by_price:
        sub = BatchBook.from_contexts([contexts[i] for i in by_price])
        solved, _ = sub.solve_yield([quotes[i].clean_price for i in by_price],
                                    guess=[bonds[quotes[i].bond_id].coupon_rate for i in by_price])
        if np.isnan(solved).any():
            bad = quotes[by_price[int(np.argmax(np.isnan(solved)))]].bond_id
            raise ValueError(f"{bad}: no time left to discount; yield is undefined")
        ys[by_price] = solved

    book = BatchBook.from_contexts(contexts)
    r = book.risk(ys)
    out = []
    for i, q in enumerate(quotes):
        dirty = float(r["dirty"][i]) if q.ytm is not None else q.clean_price + contexts[i].accrued
        risk_i = RiskResult(float(r["dirty"][i]), float(r["macaulay_duration"][i]),
                            float(r["modified_duration"][i]), float(r["convexity"][i]),
                            float(r["dv01"][i]), float(r["yield_elasticity"][i]))
        out.append(Valuation(q.bond_id, q.settlement, "yield" if q.ytm is not None else "price",
                             float(ys[i]), dirty - contexts[i].accrued, dirty, contexts[i].accrued, risk_i))
    return out
