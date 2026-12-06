"""Vectorized batch engine: price, solve and risk thousands of bonds at once.

Design: split the work by what changes.

* Term sheets and settlement dates change rarely. ``BatchBook.from_contexts``
  turns them, once, into flat NumPy arrays.
* Yields and prices change every tick. Repricing the whole book is then a
  handful of array operations with no Python loop per bond.

Layout ("ragged" / CSR): every remaining cash flow of every bond sits in ONE
flat array, bond after bond, and ``offsets[i]`` says where bond i starts:

    amounts = [ 3.5, 3.5, 103.5 | 4.0, 104.0 | 100.0 | ... ]
    times   = [ 0.3, 1.3,   2.3 | 0.8,   1.8 | 3.1   | ... ]
    offsets = [ 0,               3,            5,      ... ]

    dirty[i] = sum over bond i's slice of  amount * exp(-time * log1p(y_i / f_i))

np.add.reduceat sums each slice. A padded 2-D matrix would be simpler but
wastes work: one 30-year monthly bond (360 flows) would force every row to
360 columns, while the average bond has far fewer.

Results match the scalar engine to ~1e-13 (NumPy summation instead of
math.fsum). The scalar path stays the precision reference; tests check
that the two agree for every bond.
"""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Sequence

import numpy as np

from .instrument import Bond
from .pricer import PricingContext, build_context

PRICE_TOL = 1e-12
MAX_ITER = 100


@dataclass(frozen=True)
class BatchBook:
    bond_ids: tuple[str, ...]
    amounts: np.ndarray     # (K,) every remaining cash flow, per 100 face
    times: np.ndarray       # (K,) discount exponent in coupon periods
    row: np.ndarray         # (K,) which bond each cash flow belongs to
    offsets: np.ndarray     # (N,) start of each bond's slice
    freq: np.ndarray        # (N,)
    accrued: np.ndarray     # (N,)

    def __len__(self) -> int:
        return len(self.bond_ids)

    @property
    def n_cash_flows(self) -> int:
        return int(self.amounts.size)

    @classmethod
    def from_contexts(cls, contexts: Sequence[PricingContext]) -> "BatchBook":
        if not contexts:
            raise ValueError("empty book")
        counts = np.fromiter((len(c.times) for c in contexts), dtype=np.int64, count=len(contexts))
        if (counts == 0).any():
            raise AssertionError("every live bond has at least its principal cash flow")
        total = int(counts.sum())
        amounts = np.fromiter((a for c in contexts for a in c.amounts), dtype=float, count=total)
        times = np.fromiter((t for c in contexts for t in c.times), dtype=float, count=total)
        offsets = np.zeros(len(contexts), dtype=np.int64)
        np.cumsum(counts[:-1], out=offsets[1:])
        return cls(
            tuple(c.bond.bond_id for c in contexts), amounts, times,
            np.repeat(np.arange(len(contexts)), counts), offsets,
            np.fromiter((c.frequency for c in contexts), dtype=float, count=len(contexts)),
            np.fromiter((c.accrued for c in contexts), dtype=float, count=len(contexts)),
        )

    @classmethod
    def from_bonds(cls, bonds: Iterable[Bond], settlements: Iterable[date] | date) -> "BatchBook":
        bonds = list(bonds)
        if isinstance(settlements, date):
            settlements = [settlements] * len(bonds)
        return cls.from_contexts([build_context(b, s) for b, s in zip(bonds, settlements, strict=True)])

    def _sum(self, per_flow: np.ndarray) -> np.ndarray:
        return np.add.reduceat(per_flow, self.offsets)

    # ------------------------------------------------------------------ pricing
    def _check(self, y: np.ndarray) -> np.ndarray:
        y = np.broadcast_to(np.asarray(y, dtype=float), (len(self),))
        bad = ~np.isfinite(y) | (1 + y / self.freq <= 0)
        if bad.any():
            i = int(np.argmax(bad))
            raise ValueError(f"invalid yield {y[i]} for {self.bond_ids[i]} (must be finite and > -frequency)")
        return y

    def _pv_terms(self, y: np.ndarray) -> np.ndarray:
        log_base = np.log1p(y / self.freq)[self.row]
        with np.errstate(over="ignore"):
            return self.amounts * np.exp(-self.times * log_base)

    def dirty(self, y) -> np.ndarray:
        return self._sum(self._pv_terms(self._check(y)))

    def clean(self, y) -> np.ndarray:
        return self.dirty(y) - self.accrued

    # ------------------------------------------------------------------- risk
    def risk(self, y) -> dict[str, np.ndarray]:
        y = self._check(y)
        f = self.freq
        base = 1 + y / f
        pv = self._pv_terms(y)
        p = self._sum(pv)
        pv_t = pv * self.times
        mac = self._sum(pv_t) / f / p
        mod = mac / base
        conv = self._sum(pv_t * (self.times + 1)) / (f * f) / (p * base * base)
        return {"dirty": p, "macaulay_duration": mac, "modified_duration": mod,
                "convexity": conv, "dv01": mod * p * 1e-4, "yield_elasticity": -mod * y}

    # ------------------------------------------------------------- yield solve
    def _price_slope(self, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        pv = self._pv_terms(y)
        p = self._sum(pv)
        slope = -self._sum(pv * self.times) / self.freq / (1 + y / self.freq)
        return p, slope

    def solve_yield(self, clean_prices, guess=None) -> tuple[np.ndarray, int]:
        """Yields for clean prices, all bonds at once. Returns (yields, iterations).

        Same algorithm as the scalar solver, run on every row in lockstep:
        bracket, Newton step where it stays inside the bracket, bisection
        elsewhere. Rows that converge stop changing. Rows where no yield
        exists (zero time to discount) come back as NaN.
        """
        clean = np.broadcast_to(np.asarray(clean_prices, dtype=float), (len(self),))
        if (~np.isfinite(clean) | (clean <= 0)).any():
            raise ValueError("clean prices must be positive and finite")
        target = clean + self.accrued
        f = self.freq
        undefined = np.maximum.reduceat(self.times, self.offsets) == 0

        # bracket: price(lo) >= target >= price(hi)
        hi = np.ones(len(self))
        for _ in range(25):
            need = (self.dirty(hi) > target) & ~undefined
            if not need.any():
                break
            hi = np.where(need, hi * 2, hi)
        lo = np.zeros(len(self))
        for _ in range(60):
            need = (self.dirty(lo) < target) & ~undefined
            if not need.any():
                break
            lo = np.where(need, -f + (lo + f) * 0.5, lo)

        y = np.zeros(len(self)) if guess is None else np.broadcast_to(np.asarray(guess, float), (len(self),)).copy()
        y = np.where((y > lo) & (y < hi), y, (lo + hi) / 2)
        done = undefined.copy()
        it = 0
        for it in range(1, MAX_ITER + 1):
            p, slope = self._price_slope(y)
            diff = p - target
            done |= np.abs(diff) <= PRICE_TOL
            if done.all():
                break
            active = ~done
            lo = np.where(active & (diff > 0), y, lo)
            hi = np.where(active & (diff <= 0), y, hi)
            with np.errstate(divide="ignore", invalid="ignore"):
                newton = y - diff / slope
            ok = np.isfinite(newton) & (newton > lo) & (newton < hi)
            y_next = np.where(ok, newton, (lo + hi) / 2)
            stalled = np.abs(y_next - y) <= 1e-15 * np.maximum(1.0, np.abs(y))
            y = np.where(active, y_next, y)
            done |= active & stalled
        y = np.where(undefined, np.nan, y)
        return y, it


def _build_chunk(args: tuple[list[Bond], date]) -> list[PricingContext]:
    bonds, settlement = args
    return [build_context(b, settlement) for b in bonds]


def build_contexts(bonds: Sequence[Bond], settlement: date, workers: int | None = None,
                   chunk: int = 2_000) -> list[PricingContext]:
    """Schedules + contexts for a whole book, optionally across processes.

    This is the one-off, per-settlement-date setup cost (pure-Python date
    arithmetic, ~50 coupon periods per bond). Every bond is independent, so
    it parallelises across cores. Output order always equals input order,
    so the result is identical whatever the worker count.
    """
    workers = workers or 1
    if workers == 1 or len(bonds) < 2 * chunk:
        return _build_chunk((list(bonds), settlement))
    workers = min(workers, os.cpu_count() or 1)
    pieces = [(list(bonds[i:i + chunk]), settlement) for i in range(0, len(bonds), chunk)]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return [ctx for part in pool.map(_build_chunk, pieces) for ctx in part]


def price_book_chunked(contexts: Sequence[PricingContext], yields: np.ndarray,
                       chunk: int = 50_000) -> np.ndarray:
    """Dirty prices for a very large book, built in chunks to bound memory.

    Memory per chunk is about (cash flows in chunk) * 8 bytes * ~4 arrays,
    e.g. 50k bonds averaging 30 flows = ~48 MB.
    """
    out = np.empty(len(contexts))
    for start in range(0, len(contexts), chunk):
        book = BatchBook.from_contexts(contexts[start:start + chunk])
        out[start:start + chunk] = book.dirty(yields[start:start + chunk])
    return out
