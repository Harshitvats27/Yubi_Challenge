from datetime import date

import pytest

from bondengine import Bond, BusinessDayConvention as BDC, DayCount
from bondengine.schedule import (add_months, coupon_dates, coupon_period_containing,
                                 future_cash_flows, generate_schedule)

D = date


def bond(**kw):
    fields = dict(bond_id="B", face_value=100.0, coupon_rate=0.08, frequency=2,
                  issue_date=D(2025, 1, 15), maturity_date=D(2030, 1, 15),
                  day_count=DayCount.THIRTY_360)
    fields.update(kw)
    return Bond(**fields)


class TestAddMonths:
    def test_simple(self):
        assert add_months(D(2025, 1, 15), 6) == D(2025, 7, 15)

    def test_negative(self):
        assert add_months(D(2025, 1, 15), -6) == D(2024, 7, 15)

    def test_clamps_to_short_month(self):
        assert add_months(D(2025, 8, 31), -6) == D(2025, 2, 28)

    def test_leap_february(self):
        assert add_months(D(2024, 8, 31), -6) == D(2024, 2, 29)

    def test_end_of_month_rule(self):
        assert add_months(D(2025, 2, 28), 6, end_of_month=True) == D(2025, 8, 31)
        assert add_months(D(2025, 2, 28), 6, end_of_month=False) == D(2025, 8, 28)


class TestRegularSchedule:
    def test_count_and_amounts(self):
        flows = generate_schedule(bond())
        coupons = [f for f in flows if f.kind == "coupon"]
        assert len(coupons) == 10
        assert all(f.amount == 4.0 for f in coupons)
        assert flows[-1].kind == "principal" and flows[-1].amount == 100.0

    def test_periods_are_contiguous(self):
        coupons = [f for f in generate_schedule(bond()) if f.kind == "coupon"]
        assert coupons[0].accrual_start == D(2025, 1, 15)
        for a, b in zip(coupons, coupons[1:]):
            assert a.accrual_end == b.accrual_start
        assert coupons[-1].accrual_end == D(2030, 1, 15)

    def test_no_stub_when_aligned(self):
        assert not any(f.is_stub for f in generate_schedule(bond()))

    def test_annual_and_quarterly_and_monthly_counts(self):
        assert len(coupon_dates(bond(frequency=1))[1]) == 5
        assert len(coupon_dates(bond(frequency=4))[1]) == 20
        assert len(coupon_dates(bond(frequency=12))[1]) == 60


class TestEndOfMonth:
    def test_month_end_maturity_keeps_month_end(self):
        b = bond(issue_date=D(2025, 8, 31), maturity_date=D(2030, 8, 31))
        _, dates = coupon_dates(b)
        assert D(2026, 2, 28) in dates
        assert D(2028, 2, 29) in dates          # leap year
        assert D(2026, 8, 31) in dates          # no drift to 28 Aug
        assert all(d.day in (28, 29, 31) for d in dates)

    def test_30th_maturity_not_forced_to_31st(self):
        b = bond(issue_date=D(2025, 9, 30), maturity_date=D(2027, 9, 30))
        _, dates = coupon_dates(b)
        # 30 Sep is a month end, so the Mar dates go to 31 Mar
        assert D(2026, 3, 31) in dates


class TestStub:
    def test_short_first_period_detected(self):
        b = bond(issue_date=D(2025, 3, 1), maturity_date=D(2030, 1, 15))
        notional_start, dates = coupon_dates(b)
        assert notional_start == D(2025, 1, 15)
        assert dates[0] == D(2025, 7, 15)
        first = generate_schedule(b)[0]
        assert first.is_stub
        assert first.accrual_start == D(2025, 3, 1)

    def test_stub_coupon_is_pro_rated_30_360(self):
        b = bond(issue_date=D(2025, 3, 15), maturity_date=D(2030, 1, 15))
        first = generate_schedule(b)[0]
        # 15 Mar -> 15 Jul is 120 of 180 days
        assert first.amount == pytest.approx(4.0 * 120 / 180, abs=1e-12)

    def test_stub_coupon_is_pro_rated_icma(self):
        b = bond(issue_date=D(2026, 4, 3), maturity_date=D(2030, 11, 15), day_count=DayCount.ACT_ACT_ICMA,
                 coupon_rate=0.045)
        first = generate_schedule(b)[0]
        # notional period 15 Nov 2025 -> 15 May 2026 = 181 days; stub 3 Apr -> 15 May = 42 days
        assert first.amount == pytest.approx(2.25 * 42 / 181, abs=1e-12)


class TestActualConventions:
    def test_act_365f_coupon_follows_actual_days(self):
        b = bond(day_count=DayCount.ACT_365F, frequency=1, face_value=1000, coupon_rate=0.0925, coupon_basis="ACCRUAL",
                 issue_date=D(2027, 3, 15), maturity_date=D(2029, 3, 15))
        c1, c2 = [f for f in generate_schedule(b) if f.kind == "coupon"]
        assert c1.amount == pytest.approx(1000 * 0.0925 * 366 / 365)  # spans 29 Feb 2028
        assert c2.amount == pytest.approx(1000 * 0.0925 * 365 / 365)

    def test_act_365f_defaults_to_fixed_coupon(self):
        b = bond(day_count=DayCount.ACT_365F, frequency=1, face_value=1000, coupon_rate=0.0925,
                 issue_date=D(2027, 3, 15), maturity_date=D(2029, 3, 15))
        assert {f.amount for f in generate_schedule(b) if f.kind == "coupon"} == {92.5}

    def test_act_360_defaults_to_accrual_coupon(self):
        b = bond(day_count=DayCount.ACT_360, frequency=1, issue_date=D(2027, 1, 15), maturity_date=D(2029, 1, 15))
        c1, c2 = [f for f in generate_schedule(b) if f.kind == "coupon"]
        assert (c1.amount, c2.amount) == pytest.approx((100 * 0.08 * 365 / 360, 100 * 0.08 * 366 / 360))

    def test_icma_regular_coupons_identical_despite_unequal_days(self):
        b = bond(day_count=DayCount.ACT_ACT_ICMA)
        amounts = {f.amount for f in generate_schedule(b) if f.kind == "coupon"}
        assert amounts == {4.0}


class TestPaymentDates:
    def test_weekend_coupon_paid_next_monday(self):
        # 15 Aug 2026 is a Saturday
        b = bond(issue_date=D(2026, 2, 15), maturity_date=D(2028, 2, 15))
        cf = next(f for f in generate_schedule(b) if f.accrual_end == D(2026, 8, 15))
        assert cf.payment_date == D(2026, 8, 17)

    def test_accrual_dates_stay_unadjusted(self):
        b = bond(issue_date=D(2026, 2, 15), maturity_date=D(2028, 2, 15))
        cf = next(f for f in generate_schedule(b) if f.accrual_end == D(2026, 8, 15))
        assert cf.accrual_end.weekday() == 5

    def test_modified_following_at_month_end(self):
        b = bond(issue_date=D(2026, 4, 30), maturity_date=D(2027, 10, 31), business_day=BDC.MODIFIED_FOLLOWING)
        cf = next(f for f in generate_schedule(b) if f.accrual_end == D(2026, 10, 31))
        assert cf.payment_date == D(2026, 10, 30)


class TestZeroCoupon:
    def test_only_principal(self):
        flows = generate_schedule(bond(coupon_rate=0.0))
        assert len(flows) == 1
        assert flows[0].kind == "principal" and flows[0].amount == 100.0


class TestSettlementHelpers:
    def test_period_containing_midperiod(self):
        assert coupon_period_containing(bond(), D(2026, 3, 1)) == (D(2026, 1, 15), D(2026, 7, 15))

    def test_period_on_coupon_date_starts_new_period(self):
        assert coupon_period_containing(bond(), D(2026, 1, 15)) == (D(2026, 1, 15), D(2026, 7, 15))

    def test_period_in_stub_uses_notional_start(self):
        b = bond(issue_date=D(2025, 3, 1))
        assert coupon_period_containing(b, D(2025, 4, 1)) == (D(2025, 1, 15), D(2025, 7, 15))

    def test_settlement_outside_life_rejected(self):
        with pytest.raises(ValueError):
            coupon_period_containing(bond(), D(2030, 1, 15))

    def test_future_cash_flows_excludes_paid(self):
        flows = future_cash_flows(bond(), D(2026, 1, 15))
        assert flows[0].accrual_end == D(2026, 7, 15)
        assert len([f for f in flows if f.kind == "coupon"]) == 8
