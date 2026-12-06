"""Cross-check against QuantLib, the industry-standard open-source library.

An independent implementation agreeing to 1e-10 is strong evidence that
our conventions are right, not just self-consistent. Skipped if QuantLib
is not installed.
"""

import calendar
from datetime import date

import pytest

from bondengine import Bond, BusinessDayConvention as BDC, DayCount
from bondengine.pricer import price_from_yield
from bondengine.risk import risk
from bondengine.solver import yield_from_price

ql = pytest.importorskip("QuantLib")

FREQ = {1: "Annual", 2: "Semiannual", 4: "Quarterly", 12: "Monthly"}


def _d(x: date):
    return ql.Date(x.day, x.month, x.year)


def _ql_bond(b: Bond):
    # Our schedule applies the end-of-month rule when maturity is a month end;
    # QuantLib needs that flag set explicitly to build the same dates.
    eom = b.maturity_date.day == calendar.monthrange(b.maturity_date.year, b.maturity_date.month)[1]
    freq = getattr(ql, FREQ[b.frequency])
    sched = ql.Schedule(_d(b.issue_date), _d(b.maturity_date), ql.Period(freq), ql.NullCalendar(),
                        ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, eom)
    if b.day_count is DayCount.ACT_ACT_ICMA:
        dc = ql.ActualActual(ql.ActualActual.ISMA, sched)
    elif b.day_count is DayCount.THIRTY_360:
        dc = ql.Thirty360(ql.Thirty360.BondBasis)
    else:
        raise ValueError(b.day_count)
    return ql.FixedRateBond(0, 100.0, sched, [b.coupon_rate], dc), dc, freq


CASES = [
    # (bond, settlement, yield)
    (Bond("UST", 100, 0.04125, 2, date(2026, 2, 15), date(2031, 2, 15), DayCount.ACT_ACT_ICMA, BDC.UNADJUSTED),
     date(2026, 12, 7), 0.043),
    (Bond("STUB", 100, 0.045, 2, date(2026, 4, 3), date(2030, 11, 15), DayCount.ACT_ACT_ICMA, BDC.UNADJUSTED),
     date(2026, 4, 20), 0.05),
    (Bond("ZCB-EOM", 100, 0.0, 2, date(2026, 6, 30), date(2028, 6, 30), DayCount.ACT_ACT_ICMA, BDC.UNADJUSTED),
     date(2026, 12, 7), 0.06),
    (Bond("QTR", 100, 0.06, 4, date(2025, 3, 15), date(2035, 3, 15), DayCount.ACT_ACT_ICMA, BDC.UNADJUSTED),
     date(2027, 5, 1), 0.09),
    (Bond("ANNUAL", 100, 0.0725, 1, date(2024, 9, 1), date(2034, 9, 1), DayCount.ACT_ACT_ICMA, BDC.UNADJUSTED),
     date(2026, 12, 7), 0.068),
    (Bond("GSEC-30360", 100, 0.08, 2, date(2025, 1, 15), date(2030, 1, 15), DayCount.THIRTY_360, BDC.UNADJUSTED),
     date(2026, 4, 10), 0.0725),
    (Bond("NEG-Y", 100, 0.005, 1, date(2025, 6, 10), date(2032, 6, 10), DayCount.ACT_ACT_ICMA, BDC.UNADJUSTED),
     date(2026, 12, 7), -0.003),
]


@pytest.fixture(params=CASES, ids=[c[0].bond_id for c in CASES])
def case(request):
    b, s, y = request.param
    qb, dc, freq = _ql_bond(b)
    ql.Settings.instance().evaluationDate = _d(s)
    return b, s, y, qb, dc, freq


def test_dirty_clean_accrued_match(case):
    b, s, y, qb, dc, freq = case
    ours = price_from_yield(b, s, y)
    assert ours.dirty_price == pytest.approx(qb.dirtyPrice(y, dc, ql.Compounded, freq, _d(s)), abs=1e-10)
    assert ours.clean_price == pytest.approx(qb.cleanPrice(y, dc, ql.Compounded, freq, _d(s)), abs=1e-10)
    assert ours.accrued == pytest.approx(qb.accruedAmount(_d(s)), abs=1e-10)


def test_duration_convexity_match(case):
    b, s, y, qb, dc, freq = case
    r = risk(b, s, y)
    assert r.modified_duration == pytest.approx(
        ql.BondFunctions.duration(qb, y, dc, ql.Compounded, freq, ql.Duration.Modified, _d(s)), abs=1e-9)
    assert r.macaulay_duration == pytest.approx(
        ql.BondFunctions.duration(qb, y, dc, ql.Compounded, freq, ql.Duration.Macaulay, _d(s)), abs=1e-9)
    assert r.convexity == pytest.approx(
        ql.BondFunctions.convexity(qb, y, dc, ql.Compounded, freq, _d(s)), abs=1e-7)


def test_yield_solver_matches(case):
    b, s, y, qb, dc, freq = case
    clean = qb.cleanPrice(y, dc, ql.Compounded, freq, _d(s))
    assert yield_from_price(b, s, clean) == pytest.approx(y, abs=1e-11)
