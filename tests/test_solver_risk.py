from datetime import date

import pytest

from bondengine import Bond, BusinessDayConvention as BDC, DayCount
from bondengine.pricer import build_context, price_from_yield
from bondengine.risk import risk
from bondengine.solver import YieldSolveError, solve_yield, yield_from_price

D = date


def bond(**kw):
    fields = dict(bond_id="B", face_value=100.0, coupon_rate=0.08, frequency=2,
                  issue_date=D(2025, 1, 15), maturity_date=D(2030, 1, 15),
                  day_count=DayCount.ACT_ACT_ICMA, business_day=BDC.UNADJUSTED)
    fields.update(kw)
    return Bond(**fields)


SETTLE = D(2026, 4, 10)


class TestSolver:
    def test_par_price_gives_coupon_rate_on_coupon_date(self):
        assert yield_from_price(bond(), D(2026, 1, 15), 100.0) == pytest.approx(0.08, abs=1e-13)

    @pytest.mark.parametrize("y", [-0.01, 0.0, 0.0001, 0.05, 0.08, 0.15, 0.40])
    def test_round_trip(self, y):
        clean = price_from_yield(bond(), SETTLE, y).clean_price
        assert yield_from_price(bond(), SETTLE, clean) == pytest.approx(y, abs=1e-12)

    @pytest.mark.parametrize("clean", [1.0, 20.0, 250.0, 400.0])
    def test_extreme_prices_still_solve(self, clean):
        y = yield_from_price(bond(), SETTLE, clean)
        assert price_from_yield(bond(), SETTLE, y).clean_price == pytest.approx(clean, abs=1e-9)

    def test_bad_guess_does_not_matter(self):
        clean = price_from_yield(bond(), SETTLE, 0.07).clean_price
        for guess in (-0.9, 0.0, 5.0, 100.0):
            assert yield_from_price(bond(), SETTLE, clean, guess=guess) == pytest.approx(0.07, abs=1e-12)

    def test_converges_quickly_with_newton(self):
        ctx = build_context(bond(), SETTLE)
        target = price_from_yield(bond(), SETTLE, 0.065).dirty_price
        res = solve_yield(ctx, target, guess=0.08)
        assert res.iterations <= 8 and res.newton_steps >= res.bisection_steps

    @pytest.mark.parametrize("clean", [0.0, -5.0, float("nan"), float("inf")])
    def test_invalid_price_rejected(self, clean):
        with pytest.raises(ValueError):
            yield_from_price(bond(), SETTLE, clean)

    def test_zero_time_left_is_reported(self):
        # Found by Hypothesis: 30/360 counts 30 Jan -> 31 Jan as zero days,
        # so the final cash flow is not discounted and no yield exists.
        b = bond(coupon_rate=0.0, frequency=1, day_count=DayCount.THIRTY_360,
                 issue_date=D(2000, 1, 30), maturity_date=D(2000, 1, 31))
        assert price_from_yield(b, D(2000, 1, 30), 0.05).dirty_price == 100.0
        with pytest.raises(YieldSolveError, match="undefined"):
            yield_from_price(b, D(2000, 1, 30), 100.0)

    def test_deterministic(self):
        runs = {yield_from_price(bond(), SETTLE, 97.123456) for _ in range(5)}
        assert len(runs) == 1


class TestRisk:
    H = 1e-5

    def _bumped(self, b, s, y):
        p = lambda yy: price_from_yield(b, s, yy).dirty_price
        return p(y), p(y + self.H), p(y - self.H)

    @pytest.mark.parametrize("y", [0.01, 0.06, 0.12])
    def test_modified_duration_matches_bump(self, y):
        p0, up, dn = self._bumped(bond(), SETTLE, y)
        r = risk(bond(), SETTLE, y)
        assert r.modified_duration == pytest.approx(-(up - dn) / (2 * self.H * p0), rel=1e-7)

    @pytest.mark.parametrize("y", [0.01, 0.06, 0.12])
    def test_convexity_matches_bump(self, y):
        h = 1e-4
        p = lambda yy: price_from_yield(bond(), SETTLE, yy).dirty_price
        fd = (p(y + h) + p(y - h) - 2 * p(y)) / (h * h * p(y))
        assert risk(bond(), SETTLE, y).convexity == pytest.approx(fd, rel=1e-4)

    def test_dv01_matches_one_basis_point(self):
        p0 = price_from_yield(bond(), SETTLE, 0.07).dirty_price
        p1 = price_from_yield(bond(), SETTLE, 0.0701).dirty_price
        assert risk(bond(), SETTLE, 0.07).dv01 == pytest.approx(p0 - p1, rel=1e-3)

    def test_zero_coupon_macaulay_equals_time_to_maturity(self):
        b = bond(coupon_rate=0.0)
        w = 96 / 181   # 10 Apr -> 15 Jul 2026 over 15 Jan -> 15 Jul
        assert risk(b, SETTLE, 0.05).macaulay_duration == pytest.approx((w + 7) / 2, abs=1e-14)

    def test_coupon_bond_duration_below_maturity(self):
        r = risk(bond(), SETTLE, 0.08)
        assert 0 < r.macaulay_duration < (D(2030, 1, 15) - SETTLE).days / 365

    def test_higher_coupon_lower_duration(self):
        low = risk(bond(coupon_rate=0.02), SETTLE, 0.06).modified_duration
        high = risk(bond(coupon_rate=0.12), SETTLE, 0.06).modified_duration
        assert high < low

    def test_elasticity_definition(self):
        r = risk(bond(), SETTLE, 0.07)
        assert r.yield_elasticity == pytest.approx(-r.modified_duration * 0.07)
