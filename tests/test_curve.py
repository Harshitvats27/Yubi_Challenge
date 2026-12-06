import math
from datetime import date

import pytest

from bondengine import Bond, BusinessDayConvention as BDC, DayCount
from bondengine.curve import ZeroCurve, dirty_on_curve, load_curve, solve_spread, zspread_table
from bondengine.pricer import build_context, price_from_yield
from bondengine.quotes import Quote

D = date
B = Bond("B", 100.0, 0.07, 2, D(2025, 1, 15), D(2032, 1, 15), DayCount.ACT_ACT_ICMA, BDC.FOLLOWING)
S = D(2026, 12, 7)


def flat(z):
    return ZeroCurve((1.0, 10.0), (z, z))


@pytest.mark.parametrize("g", [1, 2, 4, 12])
def test_flat_curve_equals_yield_price(g):
    b = Bond("B", 100.0, 0.07, 2, D(2025, 1, 15), D(2032, 1, 15), DayCount.ACT_ACT_ICMA, BDC.FOLLOWING, yield_frequency=g)
    z = 0.055
    y = g * (math.exp(z / g) - 1)
    ctx = build_context(b, S)
    assert dirty_on_curve(ctx, flat(z)) == pytest.approx(price_from_yield(b, S, y).dirty_price, abs=1e-10)


@pytest.mark.parametrize("s", [-0.02, 0.0, 0.0123, 0.4])
def test_spread_round_trip(s):
    ctx = build_context(B, S)
    curve = ZeroCurve((0.5, 2.0, 8.0), (0.05, 0.06, 0.065))
    assert solve_spread(ctx, curve, dirty_on_curve(ctx, curve, s)) == pytest.approx(s, abs=1e-12)


def test_price_decreases_in_spread():
    ctx = build_context(B, S)
    c = flat(0.05)
    assert dirty_on_curve(ctx, c, 0.01) < dirty_on_curve(ctx, c, 0.0) < dirty_on_curve(ctx, c, -0.01)


def test_interpolation_and_flat_extrapolation():
    c = ZeroCurve((1.0, 3.0), (0.04, 0.06))
    assert c.rate(0.1) == 0.04 and c.rate(9) == 0.06 and c.rate(2.0) == pytest.approx(0.05)


@pytest.mark.parametrize("t,r", [((), ()), ((1.0, 1.0), (0.1, 0.1)), ((2.0, 1.0), (0.1, 0.1)),
                                 ((0.0, 1.0), (0.1, 0.1)), ((1.0,), (float("nan"),)), ((1.0, 2.0), (0.1,))])
def test_bad_curves_rejected(t, r):
    with pytest.raises(ValueError):
        ZeroCurve(t, r)


def test_load_curve_errors_cite_line(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("tenor_years,zero_rate\n1,0.05\nx,0.06\n")
    with pytest.raises(ValueError, match=r"c\.csv:3"):
        load_curve(p)


def test_zspread_table_on_flat_curve_prices_at_zero_spread():
    z = 0.055
    y = 2 * (math.exp(z / 2) - 1)
    clean = price_from_yield(B, S, y).clean_price
    row = zspread_table({"B": B}, [Quote("B", S, None, clean)], flat(z))[0]
    assert row.zspread_bp == pytest.approx(0.0, abs=1e-6) and row.rich_cheap == pytest.approx(0.0, abs=1e-8)


def test_impossible_price_fails_cleanly():
    with pytest.raises(ValueError):
        solve_spread(build_context(B, S), flat(0.05), 1e-300)
