"""Property-based tests: invariants that must hold for ANY valid bond.

Hypothesis generates hundreds of random term sheets per run and tries to
find one that breaks a rule. A fixed seed (see conftest.py) keeps runs
reproducible.
"""

from datetime import date, timedelta

from hypothesis import given, strategies as st

from bondengine import Bond, DayCount, year_fraction
from bondengine.calendar import BusinessDayConvention as BDC, get_calendar
from bondengine.schedule import coupon_dates, coupon_period_containing, generate_schedule

dates = st.dates(min_value=date(2000, 1, 1), max_value=date(2060, 12, 31))


@st.composite
def bonds(draw):
    issue = draw(st.dates(min_value=date(2000, 1, 1), max_value=date(2050, 12, 31)))
    maturity = issue + timedelta(days=draw(st.integers(min_value=1, max_value=30 * 365)))
    return Bond(
        bond_id="P",
        face_value=draw(st.floats(min_value=1, max_value=1e9, allow_nan=False)),
        coupon_rate=draw(st.one_of(st.just(0.0), st.floats(min_value=0.0001, max_value=0.25))),
        frequency=draw(st.sampled_from([1, 2, 4, 12])),
        issue_date=issue,
        maturity_date=maturity,
        day_count=draw(st.sampled_from(list(DayCount))),
        business_day=draw(st.sampled_from(list(BDC))),
        calendar=draw(st.sampled_from(["WEEKENDS_ONLY", "INDIA_SAMPLE"])),
    )


NON_ICMA = [c for c in DayCount if c is not DayCount.ACT_ACT_ICMA]


@given(a=dates, b=dates, conv=st.sampled_from(NON_ICMA))
def test_year_fraction_non_negative_and_bounded(a, b, conv):
    start, end = min(a, b), max(a, b)
    yf = year_fraction(start, end, conv)
    assert 0 <= yf <= (end - start).days / 360 + 1e-12 + 2 / 360  # 30/360 can add a couple of days


@given(a=dates, b=dates, c=dates, conv=st.sampled_from([DayCount.ACT_360, DayCount.ACT_365F, DayCount.ACT_ACT_ISDA]))
def test_actual_conventions_are_additive(a, b, c, conv):
    x, y, z = sorted([a, b, c])
    total = year_fraction(x, z, conv)
    parts = year_fraction(x, y, conv) + year_fraction(y, z, conv)
    assert abs(total - parts) < 1e-12


@given(b=bonds())
def test_schedule_is_deterministic(b):
    assert generate_schedule(b) == generate_schedule(b)


@given(b=bonds())
def test_schedule_structure(b):
    flows = generate_schedule(b)
    coupons = [f for f in flows if f.kind == "coupon"]
    principal = [f for f in flows if f.kind == "principal"]

    assert len(principal) == 1 and flows[-1] is principal[0]
    assert principal[0].amount == b.redemption_amount
    if b.is_zero_coupon:
        assert coupons == []
        return
    # first period starts at issue, periods chain, last ends at maturity
    assert coupons[0].accrual_start == b.issue_date
    assert coupons[-1].accrual_end == b.maturity_date
    for prev, nxt in zip(coupons, coupons[1:]):
        assert prev.accrual_end == nxt.accrual_start
        assert prev.payment_date <= nxt.payment_date
    # only the first period can be a stub
    assert not any(f.is_stub for f in coupons[1:])
    assert all(f.amount > 0 and f.accrual_fraction > 0 for f in coupons)


@given(b=bonds())
def test_payment_dates_are_business_days(b):
    cal = get_calendar(b.calendar)
    for f in generate_schedule(b):
        if b.business_day is BDC.UNADJUSTED:
            assert f.payment_date == f.accrual_end
        else:
            assert cal.is_business_day(f.payment_date)
            assert abs((f.payment_date - f.accrual_end).days) <= 10


@given(b=bonds())
def test_stub_never_pays_more_than_a_full_coupon(b):
    if b.is_zero_coupon or b.day_count not in (DayCount.ACT_ACT_ICMA, DayCount.THIRTY_360, DayCount.THIRTY_E_360):
        return
    first = generate_schedule(b)[0]
    assert first.amount <= b.coupon_amount * (1 + 1e-12)


@given(b=bonds())
def test_coupon_dates_spaced_by_period(b):
    notional, ds = coupon_dates(b)
    step_days = 365 // b.frequency
    for x, y in zip([notional, *ds], ds):
        assert abs((y - x).days - step_days) <= 4


@given(b=bonds(), offset=st.floats(min_value=0, max_value=0.999999))
def test_settlement_always_inside_its_period(b, offset):
    life = (b.maturity_date - b.issue_date).days
    settle = b.issue_date + timedelta(days=int(offset * life))
    if settle >= b.maturity_date:
        return
    prev, nxt = coupon_period_containing(b, settle)
    assert prev <= settle < nxt
