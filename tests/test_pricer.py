from datetime import date

import pytest

from bondengine import Bond, BusinessDayConvention as BDC, DayCount
from bondengine.pricer import accrued_interest, build_context, price_from_yield

D = date


def bond(**kw):
    fields = dict(bond_id="B", face_value=100.0, coupon_rate=0.08, frequency=2,
                  issue_date=D(2025, 1, 15), maturity_date=D(2030, 1, 15),
                  day_count=DayCount.THIRTY_360, business_day=BDC.UNADJUSTED)
    fields.update(kw)
    return Bond(**fields)


def exact_price(c, y, f, n):
    """Reference price on a coupon date, computed with 50-digit decimals.

    The textbook closed form 100*c/f*(1 - v**n)/(y/f) loses ~1e-10 to
    cancellation at very low yields, so it is not precise enough to be the
    reference for an engine that is accurate to ~1e-14.
    """
    from decimal import Decimal, localcontext
    with localcontext() as ctx:
        ctx.prec = 50
        v = 1 / (1 + Decimal(repr(y)) / f)
        cpn = Decimal(100) * Decimal(repr(c)) / f
        return float(sum(cpn * v ** k for k in range(1, n + 1)) + 100 * v ** n)


class TestOnCouponDate:
    def test_par_bond_prices_at_exactly_100(self):
        r = price_from_yield(bond(), D(2026, 1, 15), 0.08)
        assert r.dirty_price == pytest.approx(100.0, abs=1e-12)
        assert r.accrued == 0.0

    @pytest.mark.parametrize("y", [0.0001, 0.03, 0.08, 0.12, 0.25])
    def test_matches_50_digit_reference(self, y):
        r = price_from_yield(bond(), D(2026, 1, 15), y)
        assert r.dirty_price == pytest.approx(exact_price(0.08, y, 2, 8), abs=1e-12)

    def test_premium_and_discount(self):
        assert price_from_yield(bond(), D(2026, 1, 15), 0.06).clean_price > 100
        assert price_from_yield(bond(), D(2026, 1, 15), 0.10).clean_price < 100

    def test_zero_yield_is_sum_of_cash_flows(self):
        r = price_from_yield(bond(), D(2026, 1, 15), 0.0)
        assert r.dirty_price == pytest.approx(100 + 8 * 4, abs=1e-12)

    def test_negative_yield_prices_above_undiscounted(self):
        r = price_from_yield(bond(), D(2026, 1, 15), -0.005)
        assert r.dirty_price > 132


class TestAccrued:
    def test_30_360_hand_calculation(self):
        # 15 Jan -> 15 Apr = 90 of 180 days, 4.00 coupon
        assert accrued_interest(bond(), D(2026, 4, 15)) == pytest.approx(2.0, abs=1e-15)

    def test_icma_hand_calculation(self):
        b = bond(day_count=DayCount.ACT_ACT_ICMA)
        # 15 Jan -> 15 Mar 2026 = 59 days of 181 (15 Jan -> 15 Jul)
        assert accrued_interest(b, D(2026, 3, 15)) == pytest.approx(4.0 * 59 / 181, abs=1e-15)

    def test_act_365f_hand_calculation(self):
        b = bond(day_count=DayCount.ACT_365F, coupon_basis="ACCRUAL")
        assert accrued_interest(b, D(2026, 3, 15)) == pytest.approx(100 * 0.08 * 59 / 365, abs=1e-14)

    def test_act_365f_fixed_coupon_accrues_share_of_fixed_amount(self):
        b = bond(day_count=DayCount.ACT_365F)
        assert accrued_interest(b, D(2026, 3, 15)) == pytest.approx(4.0 * 59 / 181, abs=1e-14)

    def test_zero_on_coupon_date_and_issue_date(self):
        assert accrued_interest(bond(), D(2026, 7, 15)) == 0.0
        assert accrued_interest(bond(), D(2025, 1, 15)) == 0.0

    def test_stub_accrues_from_issue_not_notional_start(self):
        b = bond(issue_date=D(2025, 3, 15), day_count=DayCount.ACT_ACT_ICMA)
        # notional 15 Jan -> 15 Jul (181 days); accrual 15 Mar -> 14 Apr = 30 days
        assert accrued_interest(b, D(2025, 4, 14)) == pytest.approx(4.0 * 30 / 181, abs=1e-14)

    def test_scales_with_face(self):
        small = accrued_interest(bond(face_value=100), D(2026, 4, 15))
        big = accrued_interest(bond(face_value=10_000_000), D(2026, 4, 15))
        assert small == pytest.approx(big, abs=1e-12)   # quoted per 100 face either way

    def test_zero_coupon_never_accrues(self):
        assert accrued_interest(bond(coupon_rate=0.0), D(2026, 4, 15)) == 0.0


class TestCleanPriceContinuity:
    def test_clean_does_not_jump_across_coupon_date(self):
        b = bond()
        before = price_from_yield(b, D(2026, 7, 14), 0.07)
        on = price_from_yield(b, D(2026, 7, 15), 0.07)
        assert abs(before.clean_price - on.clean_price) < 0.01
        # while the dirty price drops by roughly the coupon
        assert before.dirty_price - on.dirty_price == pytest.approx(4.0, abs=0.05)


class TestZeroCoupon:
    def test_on_coupon_date(self):
        b = bond(coupon_rate=0.0)
        r = price_from_yield(b, D(2026, 1, 15), 0.06)
        assert r.dirty_price == pytest.approx(100 / 1.03 ** 8, abs=1e-12)

    def test_mid_period_fractional_exponent(self):
        b = bond(coupon_rate=0.0, day_count=DayCount.ACT_ACT_ICMA)
        w = 122 / 181   # 15 Mar 2026 -> 15 Jul 2026 over the 181-day period
        r = price_from_yield(b, D(2026, 3, 15), 0.06)
        assert r.dirty_price == pytest.approx(100 / 1.03 ** (w + 7), abs=1e-12)


class TestContext:
    def test_final_coupon_and_principal_share_one_time(self):
        ctx = build_context(bond(), D(2029, 9, 1))
        assert len(ctx.times) == 1 and ctx.amounts[0] == pytest.approx(104.0)

    def test_redemption_premium_included(self):
        ctx = build_context(bond(redemption=102), D(2029, 9, 1))
        assert ctx.amounts[0] == pytest.approx(106.0)

    @pytest.mark.parametrize("settle", [D(2024, 12, 31), D(2030, 1, 15), D(2031, 1, 1)])
    def test_settlement_outside_life_rejected(self, settle):
        with pytest.raises(ValueError, match="settlement"):
            price_from_yield(bond(), settle, 0.05)

    @pytest.mark.parametrize("y", [-2.0, -3.0, float("nan"), float("inf")])
    def test_impossible_yields_rejected(self, y):
        with pytest.raises(ValueError, match="yield"):
            price_from_yield(bond(), D(2026, 1, 15), y)
