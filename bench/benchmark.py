"""Throughput and latency benchmarks.

    PYTHONPATH=src python bench/benchmark.py --n 100000
    PYTHONPATH=src python bench/benchmark.py --n 20000 --quick     # what Docker runs

Full runs write bench/results.{json,md} (committed). --quick writes to out/bench/ so it never overwrites them. Every number is measured on
the machine it runs on; the machine is recorded alongside the results.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np

from bondengine.batch import BatchBook, build_contexts
from bondengine.pricer import build_context, dirty_from_context, price_from_yield
from bondengine.risk import risk_from_context
from bondengine.schedule import coupon_dates, generate_schedule
from bondengine.solver import solve_yield
from bondengine.synthetic import synthetic_book, synthetic_yields

SETTLE = date(2026, 12, 7)
OUT = Path(__file__).resolve().parent          # committed results (full run)
QUICK_OUT = OUT.parent / "out" / "bench"        # scratch (git-ignored) for --quick runs


def best_of(fn, repeat: int) -> float:
    """Best wall time over ``repeat`` runs (least affected by OS noise)."""
    times = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        times.append(time.perf_counter() - t0)
    return min(times)


def latency(fn, samples: int) -> dict[str, float]:
    ts = []
    for _ in range(samples):
        t0 = time.perf_counter_ns()
        fn()
        ts.append((time.perf_counter_ns() - t0) / 1000)  # microseconds
    ts.sort()
    q = statistics.quantiles(ts, n=100)
    return {"p50_us": q[49], "p99_us": q[98], "mean_us": statistics.fmean(ts)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100_000, help="bonds in the book")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--quick", action="store_true", help="fewer scalar samples (for Docker / CI)")
    args = ap.parse_args()
    n = args.n
    out_dir = QUICK_OUT if args.quick else OUT   # a quick run must never overwrite the committed full results
    out_dir.mkdir(parents=True, exist_ok=True)
    scalar_n = min(n, 5_000 if args.quick else 20_000)   # scalar loops are slow; time a subset

    print(f"Building synthetic book of {n:,} bonds ...", flush=True)
    bonds = synthetic_book(n, SETTLE)
    ys = synthetic_yields(n)
    y_arr = np.array(ys)

    rows = []

    def record(name, count, seconds, note=""):
        rate = count / seconds
        rows.append({"stage": name, "bonds": count, "seconds": seconds, "bonds_per_sec": rate, "note": note})
        print(f"  {name:<38} {rate:>14,.0f} bonds/s   ({seconds:.3f}s for {count:,}) {note}", flush=True)

    # 1. static setup: schedules + contexts (once per bond per settlement date)
    workers = os.cpu_count() or 1
    if workers > 1:
        t0 = time.perf_counter()
        par = build_contexts(bonds, SETTLE, workers=workers)
        record(f"context build, {workers} processes", n, time.perf_counter() - t0, "one-off per settlement date")
        del par
    t0 = time.perf_counter()
    contexts = build_contexts(bonds, SETTLE, workers=1)
    record("context build, 1 process", n, time.perf_counter() - t0, "one-off per settlement date")

    t0 = time.perf_counter()
    book = BatchBook.from_contexts(contexts)
    record("pack into arrays (once)", n, time.perf_counter() - t0)

    # 2. price from yield
    sub = contexts[:scalar_n]
    s_price = best_of(lambda: [dirty_from_context(c, y) for c, y in zip(sub, ys)], args.repeat)
    record("price, scalar loop", scalar_n, s_price)
    v_price = best_of(lambda: book.dirty(y_arr), args.repeat)
    record("price, vectorized", n, v_price)

    # 3. risk
    s_risk = best_of(lambda: [risk_from_context(c, y) for c, y in zip(sub, ys)], args.repeat)
    record("risk (dur/conv/DV01), scalar loop", scalar_n, s_risk)
    v_risk = best_of(lambda: book.risk(y_arr), args.repeat)
    record("risk (dur/conv/DV01), vectorized", n, v_risk)

    # 4. yield from price
    clean = book.clean(y_arr)
    solve_sub = sub[: scalar_n // 4]
    s_solve = best_of(lambda: [solve_yield(c, p + c.accrued, guess=0.05)
                               for c, p in zip(solve_sub, clean)], 1)
    record("yield solve, scalar loop", len(solve_sub), s_solve)
    iters = {}

    def run_solve():
        iters["y"], iters["n"] = book.solve_yield(clean, guess=0.05)
    v_solve = best_of(run_solve, args.repeat)
    record("yield solve, vectorized", n, v_solve, f"{iters['n']} lockstep iterations")

    # 5. accuracy: vectorized vs scalar reference (on the scalar subset)
    ref = np.array([dirty_from_context(c, y) for c, y in zip(sub, ys)])
    max_price_err = float(np.max(np.abs(book.dirty(y_arr)[:scalar_n] - ref)))
    ok = np.isfinite(iters["y"])
    max_yield_err = float(np.max(np.abs(iters["y"][ok] - y_arr[ok])))
    print(f"\n  max |vectorized - scalar| price  : {max_price_err:.2e} (per 100 face)")
    print(f"  max |solved - true| yield         : {max_yield_err:.2e}")

    # 6. single-bond latency
    lat_ctx = latency(lambda: dirty_from_context(contexts[0], 0.05), 20_000 if not args.quick else 5_000)
    # Term-sheet latency must not hit the schedule cache: clear it, then price
    # a different, never-seen bond on every call.
    coupon_dates.cache_clear()
    generate_schedule.cache_clear()
    fresh = iter(synthetic_book(2_000 if not args.quick else 500, SETTLE, seed=99))
    lat_full = latency(lambda: price_from_yield(next(fresh), SETTLE, 0.05), 2_000 if not args.quick else 500)
    print(f"\n  single-bond price (prebuilt context): p50 {lat_ctx['p50_us']:.2f} us, p99 {lat_ctx['p99_us']:.2f} us")
    print(f"  single-bond price (from term sheet) : p50 {lat_full['p50_us']:.2f} us, p99 {lat_full['p99_us']:.2f} us")

    speed_price = (n / v_price) / (scalar_n / s_price)
    speed_solve = (n / v_solve) / (len(solve_sub) / s_solve)
    print(f"\n  vectorized speed-up: price x{speed_price:.0f}, yield solve x{speed_solve:.0f}")

    machine = {"python": sys.version.split()[0], "numpy": np.__version__, "platform": platform.platform(),
               "processor": platform.processor() or platform.machine(), "cpus": os.cpu_count()}
    result = {"n_bonds": n, "total_cash_flows": book.n_cash_flows, "stages": rows,
              "accuracy": {"max_price_diff_vs_scalar": max_price_err, "max_yield_roundtrip_err": max_yield_err},
              "latency_prebuilt_context": lat_ctx, "latency_from_term_sheet": lat_full,
              "speedup": {"price": speed_price, "yield_solve": speed_solve}, "machine": machine}
    (out_dir / "results.json").write_text(json.dumps(result, indent=2))

    md = [f"# Benchmark results\n",
          f"{n:,} synthetic bonds (seed 42), {book.n_cash_flows:,} cash flows in total. "
          f"Python {machine['python']}, NumPy {machine['numpy']}, {machine['cpus']} CPUs, {machine['platform']}.\n",
          "| Stage | Bonds/sec | Time | Note |", "|---|---:|---:|---|"]
    md += [f"| {r['stage']} | {r['bonds_per_sec']:,.0f} | {r['seconds']:.3f}s for {r['bonds']:,} | {r['note']} |" for r in rows]
    md += ["", "| Single-bond latency | p50 | p99 |", "|---|---:|---:|",
           f"| Price, prebuilt context | {lat_ctx['p50_us']:.2f} µs | {lat_ctx['p99_us']:.2f} µs |",
           f"| Price, from term sheet | {lat_full['p50_us']:.2f} µs | {lat_full['p99_us']:.2f} µs |",
           "", f"Vectorized speed-up: **price ×{speed_price:.0f}**, **yield solve ×{speed_solve:.0f}**.  ",
           f"Max vectorized-vs-scalar price difference: {max_price_err:.1e} per 100 face. "
           f"Max yield round-trip error: {max_yield_err:.1e}."]
    (out_dir / "results.md").write_text("\n".join(md) + "\n")
    print(f"\nWrote {out_dir / 'results.json'} and {out_dir / 'results.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
