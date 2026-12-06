"""Deterministic synthetic bond book for benchmarks and stress tests.

A fixed seed means the same "random" book on every machine and every run,
so benchmark numbers and test results are reproducible.
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

from .calendar import BusinessDayConvention
from .daycount import DayCount
from .instrument import Bond

_CONVENTIONS = [DayCount.THIRTY_360, DayCount.ACT_ACT_ICMA, DayCount.ACT_365F,
                DayCount.ACT_360, DayCount.THIRTY_E_360, DayCount.ACT_ACT_ISDA]


def synthetic_book(n: int, settlement: date = date(2026, 12, 7), seed: int = 42) -> list[Bond]:
    """n live bonds on ``settlement``: 0.5 to 30 years left, mixed conventions and frequencies."""
    rng = random.Random(seed)
    bonds = []
    for i in range(n):
        years_left = rng.uniform(0.5, 30)
        maturity = settlement + timedelta(days=int(years_left * 365.25))
        age_days = rng.randint(0, 5 * 365)
        bonds.append(Bond(
            bond_id=f"SYN-{i:07d}",
            face_value=rng.choice([100.0, 1000.0, 1e5, 1e7]),
            coupon_rate=rng.choice([0.0, 0.0, round(rng.uniform(0.01, 0.12), 4)] + [round(rng.uniform(0.02, 0.10), 4)] * 4),
            frequency=rng.choice([1, 2, 2, 2, 4, 12]),
            issue_date=settlement - timedelta(days=age_days),
            maturity_date=maturity,
            day_count=rng.choice(_CONVENTIONS),
            business_day=rng.choice(list(BusinessDayConvention)),
        ))
    return bonds


def synthetic_yields(n: int, seed: int = 7) -> list[float]:
    rng = random.Random(seed)
    return [round(rng.uniform(-0.005, 0.15), 6) for _ in range(n)]


def write_sample_csvs(n: int, out_dir: str | Path, seed: int, settlement: date = date(2026, 12, 7)) -> tuple[Path, Path]:
    """Write a random term-sheet CSV and a quote CSV (half by yield, half by price).

    Used for out-of-sample stress runs: a new seed gives a book the engine
    has never seen.
    """
    from .pricer import price_from_yield

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    bonds = synthetic_book(n, settlement, seed=seed)
    ys = synthetic_yields(n, seed=seed + 1)
    rng = random.Random(seed + 2)
    bonds_path, quotes_path = out / "bonds.csv", out / "quotes.csv"
    with open(bonds_path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["bond_id", "face_value", "coupon_rate", "frequency", "issue_date", "maturity_date",
                    "day_count", "business_day", "calendar", "redemption"])
        for b in bonds:
            w.writerow([b.bond_id, b.face_value, b.coupon_rate, b.frequency, b.issue_date, b.maturity_date,
                        b.day_count.value, b.business_day.value, b.calendar, b.redemption])
    with open(quotes_path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["bond_id", "settlement_date", "yield", "clean_price"])
        for b, y in zip(bonds, ys):
            if rng.random() < 0.5:
                w.writerow([b.bond_id, settlement, y, ""])
            else:
                clean = price_from_yield(b, settlement, y).clean_price
                w.writerow([b.bond_id, settlement, "", f"{clean:.6f}"])
    return bonds_path, quotes_path
