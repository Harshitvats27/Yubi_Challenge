"""The vectorized engine must agree with the scalar (fsum) reference for every bond."""

import random
from datetime import date, timedelta

import numpy as np
import pytest
from hypothesis import given, settings, strategies as st

from bondengine import Bond, DayCount
from bondengine.batch import BatchBook, build_contexts, price_book_chunked
from bondengine.cli import main
from bondengine.loader import load_bonds
from bondengine.pricer import build_context, dirty_from_context
from bondengine.quotes import load_quotes, value, value_batch
from bondengine.risk import risk_from_context
from bondengine.solver import solve_yield
from bondengine.synthetic import synthetic_book, synthetic_yields

from test_properties import bonds as random_bonds

SETTLE = date(2026, 12, 7)
N = 3_000


@pytest.fixture(scope="module")
def book_data():
    bonds = synthetic_book(N, SETTLE)
    contexts = [build_context(b, SETTLE) for b in bonds]
    ys = np.array(synthetic_yields(N))
    return bonds, contexts, BatchBook.from_contexts(contexts), ys


def test_layout(book_data):
    _, contexts, book, _ = book_data
    assert len(book) == N
    assert book.n_cash_flows == sum(len(c.times) for c in contexts)
    assert book.offsets[0] == 0 and (np.diff(book.offsets) > 0).all()


def test_prices_match_scalar(book_data):
    _, contexts, book, ys = book_data
    ref = np.array([dirty_from_context(c, y) for c, y in zip(contexts, ys)])
    assert np.max(np.abs(book.dirty(ys) - ref)) < 1e-10
    assert np.allclose(book.clean(ys), ref - book.accrued, atol=1e-10, rtol=0)


def test_risk_matches_scalar(book_data):
    _, contexts, book, ys = book_data
    r = book.risk(ys)
    for i in range(0, N, 7):
        s = risk_from_context(contexts[i], ys[i])
        assert r["modified_duration"][i] == pytest.approx(s.modified_duration, rel=1e-12, abs=1e-12)
        assert r["macaulay_duration"][i] == pytest.approx(s.macaulay_duration, rel=1e-12, abs=1e-12)
        assert r["convexity"][i] == pytest.approx(s.convexity, rel=1e-11, abs=1e-11)
        assert r["dv01"][i] == pytest.approx(s.dv01, rel=1e-12, abs=1e-15)


def test_vectorized_solver_round_trip_and_matches_scalar(book_data):
    _, contexts, book, ys = book_data
    clean = book.clean(ys)
    solved, iters = book.solve_yield(clean, guess=0.05)
    assert np.isfinite(solved).all()
    assert np.max(np.abs(solved - ys)) < 1e-10
    assert iters < 50
    for i in range(0, N, 97):
        scalar = solve_yield(contexts[i], clean[i] + contexts[i].accrued, guess=0.05).ytm
        assert solved[i] == pytest.approx(scalar, abs=1e-11)


def test_solver_flags_undefined_rows_as_nan():
    zero_time = Bond("Z", 100, 0.0, 1, date(2000, 1, 30), date(2000, 1, 31), DayCount.THIRTY_360)
    normal = Bond("N", 100, 0.05, 2, date(1999, 1, 15), date(2004, 1, 15), DayCount.THIRTY_360)
    book = BatchBook.from_bonds([zero_time, normal], date(2000, 1, 30))
    solved, _ = book.solve_yield([100.0, 101.0])
    assert np.isnan(solved[0]) and np.isfinite(solved[1])


def test_invalid_inputs_rejected(book_data):
    _, _, book, ys = book_data
    bad = ys.copy(); bad[5] = np.nan
    with pytest.raises(ValueError, match="invalid yield"):
        book.dirty(bad)
    bad[5] = -20.0   # below -frequency for every bond (max frequency 12)
    with pytest.raises(ValueError, match="invalid yield"):
        book.dirty(bad)
    with pytest.raises(ValueError, match="positive"):
        book.solve_yield(np.zeros(len(book)))
    with pytest.raises(ValueError, match="empty"):
        BatchBook.from_contexts([])


def test_deterministic_bitwise(book_data):
    _, contexts, book, ys = book_data
    again = BatchBook.from_contexts(contexts)
    assert np.array_equal(book.dirty(ys), again.dirty(ys))
    assert np.array_equal(book.solve_yield(book.clean(ys))[0], again.solve_yield(again.clean(ys))[0])


def test_order_of_book_does_not_change_any_price(book_data):
    _, contexts, book, ys = book_data
    perm = list(range(N)); random.Random(3).shuffle(perm)
    shuffled = BatchBook.from_contexts([contexts[i] for i in perm])
    assert np.array_equal(shuffled.dirty(ys[perm]), book.dirty(ys)[perm])


def test_scalar_yield_broadcasts(book_data):
    _, _, book, _ = book_data
    assert np.array_equal(book.dirty(0.05), book.dirty(np.full(len(book), 0.05)))


def test_chunked_equals_single_book(book_data):
    _, contexts, book, ys = book_data
    assert np.array_equal(price_book_chunked(contexts, ys, chunk=700), book.dirty(ys))


def test_parallel_build_identical_to_serial(book_data):
    bonds, contexts, _, _ = book_data
    par = build_contexts(bonds, SETTLE, workers=2, chunk=500)
    assert par == contexts


@settings(max_examples=60)
@given(st.lists(random_bonds(), min_size=1, max_size=25), st.data())
def test_random_books_match_scalar(bond_list, data):
    settles, contexts = [], []
    for b in bond_list:
        life = (b.maturity_date - b.issue_date).days
        s = b.issue_date + timedelta(days=data.draw(st.integers(0, life - 1)))
        contexts.append(build_context(b, s))
    ys = np.array(data.draw(st.lists(st.floats(-0.02, 0.3), min_size=len(contexts), max_size=len(contexts))))
    book = BatchBook.from_contexts(contexts)
    ref = np.array([dirty_from_context(c, y) for c, y in zip(contexts, ys)])
    assert np.allclose(book.dirty(ys), ref, rtol=1e-12, atol=1e-11)


def test_value_batch_equals_value():
    bonds = {b.bond_id: b for b in load_bonds("data/sample_bonds.csv")}
    quotes = load_quotes("data/sample_quotes.csv")
    for v, q in zip(value_batch(bonds, quotes), quotes):
        s = value(bonds[q.bond_id], q)
        assert v.ytm == pytest.approx(s.ytm, abs=1e-11)
        assert v.clean_price == pytest.approx(s.clean_price, abs=1e-10)
        assert v.dirty_price == pytest.approx(s.dirty_price, abs=1e-10)
        assert v.risk.modified_duration == pytest.approx(s.risk.modified_duration, abs=1e-10)


def test_cli_engines_agree(capsys):
    import json
    main(["price", "data/sample_bonds.csv", "data/sample_quotes.csv", "--json"])
    scalar = json.loads(capsys.readouterr().out)
    main(["price", "data/sample_bonds.csv", "data/sample_quotes.csv", "--json", "--engine", "vectorized"])
    vec = json.loads(capsys.readouterr().out)
    for a, b in zip(scalar, vec):
        assert a["bond_id"] == b["bond_id"]
        for k in ("ytm", "clean_price", "dirty_price", "modified_duration", "convexity"):
            assert a[k] == pytest.approx(b[k], abs=1e-9)
