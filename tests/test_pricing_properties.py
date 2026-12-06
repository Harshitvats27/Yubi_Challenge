"""Pricing invariants that must hold for ANY valid bond, settlement and yield."""

from datetime import timedelta

from hypothesis import assume, given, strategies as st

from bondengine.pricer import build_context, dirty_from_context, price_from_yield
from bondengine.risk import risk_from_context
from bondengine.solver import yield_from_price

from test_properties import bonds

yields = st.floats(min_value=-0.02, max_value=0.30, allow_nan=False)


@st.composite
def priced(draw):
    b = draw(bonds())
    life = (b.maturity_date - b.issue_date).days
    settle = b.issue_date + timedelta(days=draw(st.integers(min_value=0, max_value=life - 1)))
    return b, settle, draw(yields)


@given(priced())
def test_dirty_equals_clean_plus_accrued(case):
    b, s, y = case
    r = price_from_yield(b, s, y)
    assert abs(r.dirty_price - (r.clean_price + r.accrued)) < 1e-12 * max(1.0, r.dirty_price)


@given(priced())
def test_price_positive_and_accrued_bounded(case):
    b, s, y = case
    r = price_from_yield(b, s, y)
    assert r.dirty_price > 0
    # accrued never exceeds one full coupon (per 100 face), stub or not
    assert 0 <= r.accrued <= 100 * b.coupon_rate / b.frequency * (1 + 1e-9) + 100 * b.coupon_rate * 0.02


@given(priced(), st.floats(min_value=1e-4, max_value=0.05))
def test_price_strictly_decreasing_and_convex_in_yield(case, h):
    b, s, y = case
    ctx = build_context(b, s)
    assume(max(ctx.times) > 0)   # see test_zero_time_left_is_reported in test_solver_risk.py
    lo, mid, hi = (dirty_from_context(ctx, y - h), dirty_from_context(ctx, y), dirty_from_context(ctx, y + h))
    assert lo > mid > hi
    assert lo + hi >= 2 * mid * (1 - 1e-12)


@given(priced())
def test_yield_price_yield_round_trip(case):
    b, s, y = case
    assume(max(build_context(b, s).times) > 0)
    r = price_from_yield(b, s, y)
    assume(r.clean_price > 1e-6)
    y2 = yield_from_price(b, s, r.clean_price)
    assert abs(y2 - y) < 1e-9


@given(priced())
def test_pricing_is_deterministic(case):
    b, s, y = case
    assert price_from_yield(b, s, y) == price_from_yield(b, s, y)


@given(priced())
def test_duration_matches_finite_difference(case):
    b, s, y = case
    ctx = build_context(b, s)
    h = 1e-6
    up, dn = dirty_from_context(ctx, y + h), dirty_from_context(ctx, y - h)
    r = risk_from_context(ctx, y)
    fd = -(up - dn) / (2 * h * r.dirty_price)
    assert abs(r.modified_duration - fd) <= 1e-5 * max(1.0, r.modified_duration)
    assert 0 <= r.macaulay_duration <= (b.maturity_date - s).days / 365 * 1.02 + 0.1
    assert r.convexity >= 0
