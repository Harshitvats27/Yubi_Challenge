from datetime import date

import pytest

from bondengine import Bond, BusinessDayConvention as BDC, DayCount
from bondengine.pricer import price_from_yield
from bondengine.risk import risk
from bondengine.solver import yield_from_price

ql = pytest.importorskip("QuantLib")

FREQ = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}
BDCS = {BDC.UNADJUSTED: ql.Unadjusted, BDC.FOLLOWING: ql.Following,
        BDC.MODIFIED_FOLLOWING: ql.ModifiedFollowing, BDC.PRECEDING: ql.Preceding}


def qd(x):
    return ql.Date(x.day, x.month, x.year)


def qdc(b, sched):
    return {DayCount.THIRTY_360: lambda: ql.Thirty360(ql.Thirty360.BondBasis),
            DayCount.THIRTY_E_360: lambda: ql.Thirty360(ql.Thirty360.European),
            DayCount.ACT_360: ql.Actual360,
            DayCount.ACT_365F: ql.Actual365Fixed,
            DayCount.ACT_ACT_ISDA: lambda: ql.ActualActual(ql.ActualActual.ISDA),
            DayCount.ACT_ACT_ICMA: lambda: ql.ActualActual(ql.ActualActual.ISMA, sched)}[b.day_count]()


def qbond(b):
    eom = (b.maturity_date.month != (date.fromordinal(b.maturity_date.toordinal() + 1)).month)
    sched = ql.Schedule(qd(b.issue_date), qd(b.maturity_date), ql.Period(FREQ[b.frequency]), ql.NullCalendar(),
                        ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, eom)
    dc = qdc(b, sched)
    pay = ql.NullCalendar() if b.discount_on == "SCHEDULED" else ql.WeekendsOnly()
    qb = ql.FixedRateBond(0, 100.0 * b.face_value / 100.0, sched, [b.coupon_rate], dc, BDCS[b.business_day],
                          b.redemption, ql.Date(), pay)
    return qb, dc, FREQ[b.compounding]


def mk(i, cpn, f, issue, mat, dcn, bdc, **kw):
    return Bond(i, 100.0, cpn, f, issue, mat, dcn, bdc, coupon_basis="ACCRUAL", **kw)


D = date
S = D(2026, 12, 7)
CASES = [
    (mk("30-EOM-FOL", 0.06, 2, D(2025, 8, 31), D(2030, 8, 31), DayCount.THIRTY_360, BDC.FOLLOWING), S, 0.07),
    (mk("30-WKND", 0.06, 2, D(2025, 8, 17), D(2030, 8, 17), DayCount.THIRTY_360, BDC.FOLLOWING), S, 0.07),
    (mk("365F-MF", 0.0925, 1, D(2025, 3, 15), D(2029, 3, 15), DayCount.ACT_365F, BDC.MODIFIED_FOLLOWING), S, 0.095),
    (mk("360-PRE", 0.06, 4, D(2026, 1, 17), D(2031, 1, 17), DayCount.ACT_360, BDC.PRECEDING), S, 0.055),
    (mk("ISDA-FOL", 0.05, 2, D(2025, 8, 29), D(2029, 2, 28), DayCount.ACT_ACT_ISDA, BDC.FOLLOWING), S, 0.048),
    (mk("30E-MF", 0.0325, 1, D(2026, 3, 20), D(2032, 3, 20), DayCount.THIRTY_E_360, BDC.MODIFIED_FOLLOWING), S, 0.04),
    (mk("365F-M-YF1", 0.105, 12, D(2026, 1, 31), D(2028, 1, 31), DayCount.ACT_365F, BDC.FOLLOWING, yield_frequency=1), S, 0.11),
    (mk("ICMA-YF4", 0.045, 2, D(2026, 4, 3), D(2030, 11, 15), DayCount.ACT_ACT_ICMA, BDC.UNADJUSTED, yield_frequency=4), D(2026, 4, 20), 0.05),
    (mk("30-STUB-Q", 0.08, 4, D(2026, 11, 20), D(2029, 8, 31), DayCount.THIRTY_360, BDC.FOLLOWING), D(2026, 12, 7), 0.09),
    (mk("360-SCHED", 0.06, 4, D(2026, 1, 17), D(2031, 1, 17), DayCount.ACT_360, BDC.PRECEDING, discount_on="SCHEDULED"), S, 0.055),
    (mk("365F-NEG", 0.01, 2, D(2025, 6, 10), D(2032, 6, 10), DayCount.ACT_365F, BDC.FOLLOWING), S, -0.004),
]


@pytest.fixture(params=CASES, ids=[c[0].bond_id for c in CASES])
def case(request):
    b, s, y = request.param
    qb, dc, g = qbond(b)
    ql.Settings.instance().evaluationDate = qd(s)
    return b, s, y, qb, dc, g


def test_prices_and_accrued(case):
    b, s, y, qb, dc, g = case
    r = price_from_yield(b, s, y)
    assert r.dirty_price == pytest.approx(qb.dirtyPrice(y, dc, ql.Compounded, g, qd(s)), abs=1e-10)
    assert r.clean_price == pytest.approx(qb.cleanPrice(y, dc, ql.Compounded, g, qd(s)), abs=1e-10)
    assert r.accrued == pytest.approx(qb.accruedAmount(qd(s)), abs=1e-10)


def test_risk(case):
    b, s, y, qb, dc, g = case
    r = risk(b, s, y)
    f = lambda t: ql.BondFunctions.duration(qb, y, dc, ql.Compounded, g, t, qd(s))
    assert r.macaulay_duration == pytest.approx(f(ql.Duration.Macaulay), abs=1e-9)
    assert r.modified_duration == pytest.approx(f(ql.Duration.Modified), abs=1e-9)
    assert r.convexity == pytest.approx(ql.BondFunctions.convexity(qb, y, dc, ql.Compounded, g, qd(s)), abs=1e-7)


def test_yield_solver(case):
    b, s, y, qb, dc, g = case
    clean = qb.cleanPrice(y, dc, ql.Compounded, g, qd(s))
    assert yield_from_price(b, s, clean) == pytest.approx(y, abs=1e-10)
