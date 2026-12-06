from datetime import date

import pytest

from bondengine import Bond, BusinessDayConvention as BDC, DayCount
from bondengine.pricer import build_context, price_from_yield
from bondengine.quotes import Quote, value, value_batch
from bondengine.schedule import generate_schedule
from bondengine.risk import risk
from bondengine.solver import yield_from_price

D = date


def bond(**kw):
    f = dict(bond_id="B", face_value=100.0, coupon_rate=0.0925, frequency=1, issue_date=D(2025, 3, 15),
             maturity_date=D(2030, 3, 15), day_count=DayCount.ACT_365F, business_day=BDC.UNADJUSTED)
    f.update(kw)
    return Bond(**f)


@pytest.mark.parametrize("dc", [DayCount.THIRTY_360, DayCount.THIRTY_E_360, DayCount.ACT_ACT_ICMA])
def test_period_count_conventions_are_par_at_coupon_rate(dc):
    b = bond(day_count=dc, coupon_basis="FIXED", frequency=2, coupon_rate=0.08)
    assert price_from_yield(b, b.issue_date, 0.08).dirty_price == pytest.approx(100.0, abs=1e-9)


@pytest.mark.parametrize("dc", [DayCount.ACT_365F, DayCount.ACT_ACT_ISDA])
def test_actual_day_conventions_pay_term_sheet_coupon_and_time_is_day_based(dc):
    b = bond(day_count=dc, coupon_basis="FIXED")
    assert {cf.amount for cf in generate_schedule(b) if cf.kind == "coupon"} == {9.25}
    p = price_from_yield(b, D(2025, 3, 15), 0.0925).dirty_price
    assert p != 100.0 and abs(p - 100.0) < 0.1


def test_accrual_basis_is_not_par_across_leap_year():
    assert price_from_yield(bond(coupon_basis="ACCRUAL"), D(2025, 3, 15), 0.0925).dirty_price != pytest.approx(100.0, abs=1e-6)


def test_payment_date_adjustment_delays_cash_and_lowers_price():
    kw = dict(day_count=DayCount.THIRTY_360, frequency=2, issue_date=D(2025, 8, 17), maturity_date=D(2030, 8, 17),
              coupon_rate=0.06, business_day=BDC.FOLLOWING)
    pay = price_from_yield(bond(**kw), D(2026, 12, 7), 0.07).dirty_price
    sched = price_from_yield(bond(discount_on="SCHEDULED", **kw), D(2026, 12, 7), 0.07).dirty_price
    assert pay < sched
    assert sched - pay == pytest.approx(0.03198, abs=2e-5)


def test_unadjusted_convention_makes_both_discount_modes_identical():
    a = price_from_yield(bond(), D(2026, 12, 7), 0.07).dirty_price
    assert a == price_from_yield(bond(discount_on="SCHEDULED"), D(2026, 12, 7), 0.07).dirty_price


def test_yield_frequency_changes_compounding_not_cash_flows():
    m = bond(frequency=12, coupon_rate=0.105, day_count=DayCount.THIRTY_360)
    a = bond(frequency=12, coupon_rate=0.105, day_count=DayCount.THIRTY_360, yield_frequency=1)
    s = D(2026, 12, 7)
    assert build_context(m, s).amounts == build_context(a, s).amounts
    y_a = 0.11
    y_m = 12 * ((1 + y_a) ** (1 / 12) - 1)
    assert price_from_yield(a, s, y_a).dirty_price == pytest.approx(price_from_yield(m, s, y_m).dirty_price, abs=1e-10)
    clean = price_from_yield(a, s, y_a).clean_price
    assert yield_from_price(a, s, clean) == pytest.approx(y_a, abs=1e-12)
    assert risk(a, s, y_a).modified_duration > 0


def test_invalid_new_fields_rejected():
    for kw in ({"yield_frequency": 3}, {"coupon_basis": "X"}, {"discount_on": "NEVER"}):
        with pytest.raises(ValueError):
            bond(**kw)


def test_weekend_settlement_rejected_in_strict_mode_by_both_engines():
    b = bond()
    q = Quote("B", D(2026, 12, 5), 0.07, None)
    with pytest.raises(ValueError, match="not a business day"):
        value(b, q, strict=True)
    with pytest.raises(ValueError, match="not a business day"):
        value_batch({"B": b}, [q], strict=True)


def test_weekend_settlement_warns_but_prices_by_default():
    b = bond()
    q = Quote("B", D(2026, 12, 5), 0.07, None)
    with pytest.warns(UserWarning, match="not a business day"):
        v = value(b, q)
    with pytest.warns(UserWarning, match="not a business day"):
        w = value_batch({"B": b}, [q])[0]
    assert v.dirty_price == pytest.approx(w.dirty_price, abs=1e-12)


def test_holiday_settlement_flagged():
    b = bond(calendar="INDIA_SAMPLE")
    with pytest.raises(ValueError, match="not a business day"):
        value(b, Quote("B", D(2026, 10, 2), 0.07, None), strict=True)


def test_adjusted_payment_never_precedes_settlement_edge():
    b = bond(business_day=BDC.PRECEDING, frequency=12, coupon_rate=0.06, day_count=DayCount.ACT_360)
    r = price_from_yield(b, D(2026, 12, 6), 0.06)
    assert r.dirty_price > 0
