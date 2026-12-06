"""Command line entry point.

    python -m bondengine schedule data/sample_bonds.csv
    python -m bondengine schedule data/sample_bonds.csv --bond GSEC-2030 --json
    python -m bondengine price data/sample_bonds.csv data/sample_quotes.csv [--json]
    python -m bondengine zspread data/sample_bonds.csv data/sample_quotes.csv data/sample_curve.csv
    python -m bondengine demand data/sample_demand.csv [--bonds B --quotes Q]
"""

from __future__ import annotations

import argparse
import json
import sys

from .curve import load_curve, zspread_table
from .demand import fit_all, load_demand, yield_demand_elasticity
from .loader import load_bonds
from .quotes import load_quotes, value, value_batch
from .schedule import generate_schedule
from .solver import YieldSolveError
from .synthetic import write_sample_csvs


def _cmd_schedule(args: argparse.Namespace) -> int:
    bonds = load_bonds(args.csv)
    if args.bond:
        bonds = [b for b in bonds if b.bond_id == args.bond]
        if not bonds:
            print(f"No bond with id {args.bond!r}", file=sys.stderr)
            return 1

    if args.json:
        out = {
            b.bond_id: [
                {"accrual_start": cf.accrual_start.isoformat(), "accrual_end": cf.accrual_end.isoformat(),
                 "payment_date": cf.payment_date.isoformat(), "amount": round(cf.amount, 10),
                 "kind": cf.kind, "accrual_fraction": round(cf.accrual_fraction, 12), "is_stub": cf.is_stub}
                for cf in generate_schedule(b)
            ]
            for b in bonds
        }
        json.dump(out, sys.stdout, indent=2)
        print()
        return 0

    for b in bonds:
        flows = generate_schedule(b)
        print(f"\n{b.bond_id}  {b.coupon_rate:.3%} x{b.frequency}/yr  {b.day_count.value}  "
              f"{b.issue_date} -> {b.maturity_date}  ({len(flows)} cash flows)")
        print(f"  {'accrual start':<13} {'coupon date':<11} {'paid on':<11} {'kind':<9} {'yf':>8} {'amount':>14}")
        for cf in flows:
            tag = " stub" if cf.is_stub else ""
            print(f"  {cf.accrual_start!s:<13} {cf.accrual_end!s:<11} {cf.payment_date!s:<11} "
                  f"{cf.kind:<9} {cf.accrual_fraction:>8.5f} {cf.amount:>14,.4f}{tag}")
        total = sum(cf.amount for cf in flows)
        print(f"  total undiscounted: {total:,.4f}")
    return 0


def _cmd_price(args: argparse.Namespace) -> int:
    bonds = {b.bond_id: b for b in load_bonds(args.bonds)}
    quotes = load_quotes(args.quotes)
    if args.engine == "vectorized":
        results = value_batch(bonds, quotes, args.strict_settlement)
    else:
        results = []
        for q in quotes:
            if q.bond_id not in bonds:
                raise ValueError(f"quote for unknown bond {q.bond_id!r}")
            results.append(value(bonds[q.bond_id], q, args.strict_settlement))

    if args.json:
        json.dump([{
            "bond_id": v.bond_id, "settlement": v.settlement.isoformat(), "input": v.input_kind,
            "ytm": round(v.ytm, 12), "clean_price": round(v.clean_price, 10),
            "dirty_price": round(v.dirty_price, 10), "accrued": round(v.accrued, 10),
            "macaulay_duration": round(v.risk.macaulay_duration, 10),
            "modified_duration": round(v.risk.modified_duration, 10),
            "convexity": round(v.risk.convexity, 10), "dv01": round(v.risk.dv01, 10),
            "yield_elasticity": round(v.risk.yield_elasticity, 10),
        } for v in results], sys.stdout, indent=2)
        print()
        return 0

    print(f"{'bond':<20} {'settle':<10} {'in':<5} {'YTM %':>9} {'clean':>10} {'accrued':>9} "
          f"{'dirty':>10} {'MacDur':>7} {'ModDur':>7} {'Convex':>8} {'DV01':>7}")
    for v in results:
        r = v.risk
        print(f"{v.bond_id:<20} {v.settlement!s:<10} {v.input_kind:<5} {v.ytm * 100:>9.5f} {v.clean_price:>10.5f} "
              f"{v.accrued:>9.5f} {v.dirty_price:>10.5f} {r.macaulay_duration:>7.3f} {r.modified_duration:>7.3f} "
              f"{r.convexity:>8.3f} {r.dv01:>7.4f}")
    print("\nPrices per 100 face. Durations in years. DV01 = price change per 100 face for a 1bp yield move.")
    return 0


def _cmd_zspread(args: argparse.Namespace) -> int:
    rows = zspread_table({b.bond_id: b for b in load_bonds(args.bonds)}, load_quotes(args.quotes), load_curve(args.curve),
                         args.strict_settlement)
    if args.json:
        json.dump([{"bond_id": r.bond_id, "settlement": r.settlement.isoformat(), "market_clean": round(r.market_clean, 10),
                    "curve_clean": round(r.curve_clean, 10), "rich_cheap": round(r.rich_cheap, 10),
                    "zspread_bp": round(r.zspread_bp, 8)} for r in rows], sys.stdout, indent=2)
        print()
        return 0
    print(f"{'bond':<20} {'settle':<10} {'market':>10} {'curve':>10} {'mkt-curve':>10} {'Z-spread bp':>12}")
    for r in rows:
        print(f"{r.bond_id:<20} {r.settlement!s:<10} {r.market_clean:>10.5f} {r.curve_clean:>10.5f} "
              f"{r.rich_cheap:>10.5f} {r.zspread_bp:>12.3f}")
    return 0


def _cmd_demand(args: argparse.Namespace) -> int:
    fits = fit_all(load_demand(args.demand))
    risks = {}
    if args.bonds and args.quotes:
        bonds = {b.bond_id: b for b in load_bonds(args.bonds)}
        risks = {q.bond_id: value(bonds[q.bond_id], q).risk for q in load_quotes(args.quotes) if q.bond_id in bonds}
    rows = []
    for k, f in fits.items():
        ye = yield_demand_elasticity(f, risks[k]) if k in risks else None
        rows.append({"bond_id": k, "points": f.n, "price_elasticity": round(f.elasticity, 8), "kind": f.kind,
                     "r2": round(f.r2, 8), "arc": [round(a[2], 8) for a in f.arcs],
                     "yield_elasticity_of_demand": None if ye is None else round(ye, 8)})
    if args.json:
        json.dump(rows, sys.stdout, indent=2)
        print()
        return 0
    print(f"{'bond':<20} {'pts':>3} {'elasticity':>11} {'kind':<10} {'R2':>7} {'dlnQ/dlny':>10}")
    for r in rows:
        ye = "" if r["yield_elasticity_of_demand"] is None else f"{r['yield_elasticity_of_demand']:.3f}"
        print(f"{r['bond_id']:<20} {r['points']:>3} {r['price_elasticity']:>11.4f} {r['kind']:<10} {r['r2']:>7.4f} {ye:>10}")
    print("\nElasticity = dlnQ/dlnP from a log-log fit; |e|>1 elastic. dlnQ/dlny chains it with -ModDur*y.")
    return 0


def _cmd_generate(args: argparse.Namespace) -> int:
    b, q = write_sample_csvs(args.n, args.out, args.seed)
    print(f"wrote {args.n:,} bonds to {b} and quotes to {q} (seed {args.seed})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bondengine", description="High-precision bond pricing engine")
    sub = parser.add_subparsers(dest="command", required=True)
    sch = sub.add_parser("schedule", help="print cash-flow schedules for bonds in a CSV")
    sch.add_argument("csv")
    sch.add_argument("--bond", help="only this bond_id")
    sch.add_argument("--json", action="store_true", help="machine-readable output")
    sch.set_defaults(func=_cmd_schedule)
    pr = sub.add_parser("price", help="price quotes (yield or clean price) with risk measures")
    pr.add_argument("bonds", help="term sheet CSV")
    pr.add_argument("quotes", help="quotes CSV: bond_id, settlement_date, yield OR clean_price")
    pr.add_argument("--json", action="store_true")
    pr.add_argument("--engine", choices=["scalar", "vectorized"], default="scalar",
                    help="scalar = exact reference (math.fsum); vectorized = NumPy batch engine")
    pr.add_argument("--strict-settlement", action="store_true", help="reject non-business-day settlement instead of warning")
    pr.set_defaults(func=_cmd_price)
    zs = sub.add_parser("zspread", help="Z-spread over a zero curve, and rich/cheap versus the curve")
    zs.add_argument("bonds")
    zs.add_argument("quotes")
    zs.add_argument("curve", help="CSV: tenor_years, zero_rate (continuous, decimal)")
    zs.add_argument("--json", action="store_true")
    zs.add_argument("--strict-settlement", action="store_true")
    zs.set_defaults(func=_cmd_zspread)
    dm = sub.add_parser("demand", help="price elasticity of demand from (price, quantity) observations")
    dm.add_argument("demand", help="CSV: bond_id, price, quantity")
    dm.add_argument("--bonds")
    dm.add_argument("--quotes")
    dm.add_argument("--json", action="store_true")
    dm.set_defaults(func=_cmd_demand)
    gen = sub.add_parser("generate", help="write a random out-of-sample book (bonds.csv + quotes.csv)")
    gen.add_argument("--n", type=int, default=10_000)
    gen.add_argument("--seed", type=int, default=2026)
    gen.add_argument("--out", default="out/stress")
    gen.set_defaults(func=_cmd_generate)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, YieldSolveError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # output piped into `head` etc.
        sys.stderr.close()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
