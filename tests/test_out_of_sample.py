"""Out-of-sample and stress behaviour: unseen books, messy-but-valid input, hostile input."""

import json

import numpy as np
import pytest

from bondengine import DayCount
from bondengine.cli import main
from bondengine.loader import load_bonds
from bondengine.quotes import load_quotes, value, value_batch
from bondengine.synthetic import write_sample_csvs


@pytest.mark.parametrize("seed", [1, 77, 31337])
def test_unseen_books_price_identically_in_both_engines(tmp_path, seed):
    b_path, q_path = write_sample_csvs(400, tmp_path, seed=seed)
    bonds = {b.bond_id: b for b in load_bonds(b_path)}
    quotes = load_quotes(q_path)
    vec = value_batch(bonds, quotes)
    for v, q in zip(vec, quotes):
        s = value(bonds[q.bond_id], q)
        assert v.ytm == pytest.approx(s.ytm, abs=1e-10)
        assert v.dirty_price == pytest.approx(s.dirty_price, abs=1e-9)
        assert v.dirty_price == pytest.approx(v.clean_price + v.accrued, abs=1e-9)
        if q.clean_price is not None:          # price-quoted rows: solved yield reprices the quote
            assert v.clean_price == pytest.approx(q.clean_price, abs=1e-9)
        assert v.risk.modified_duration >= 0 and v.risk.convexity >= 0


def test_generate_command_and_price_round_trip(tmp_path, capsys):
    assert main(["generate", "--n", "200", "--seed", "5", "--out", str(tmp_path)]) == 0
    capsys.readouterr()
    assert main(["price", str(tmp_path / "bonds.csv"), str(tmp_path / "quotes.csv"),
                 "--json", "--engine", "vectorized"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 200 and all(np.isfinite(r["ytm"]) for r in rows)


def test_generated_books_are_reproducible(tmp_path):
    a = write_sample_csvs(50, tmp_path / "a", seed=9)
    b = write_sample_csvs(50, tmp_path / "b", seed=9)
    assert a[0].read_text() == b[0].read_text() and a[1].read_text() == b[1].read_text()


@pytest.mark.parametrize("text,expected", [
    ("Actual/365 Fixed", DayCount.ACT_365F), ("Act/Act (ISMA)", DayCount.ACT_ACT_ICMA),
    ("ACT/ACT ICMA", DayCount.ACT_ACT_ICMA), ("Actual/Actual ISDA", DayCount.ACT_ACT_ISDA),
    ("30/360 US", DayCount.THIRTY_360), ("30E/360 ICMA", DayCount.THIRTY_E_360),
])
def test_common_day_count_spellings(text, expected):
    assert DayCount.parse(text) is expected


def test_messy_but_valid_csv(tmp_path):
    p = tmp_path / "b.csv"
    p.write_text("bond_id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count\n"
                 " A ,100,0.07,Semiannual,2025-01-15,2030-01-15,Actual/365 Fixed\n"
                 "B,1000,0.05,quarterly,2025-03-01,2029-03-01,act/act (isma)\n")
    bonds = load_bonds(p)
    assert [b.bond_id for b in bonds] == ["A", "B"]
    assert bonds[0].frequency == 2 and bonds[1].frequency == 4


@pytest.mark.parametrize("row,message", [
    ("X,100,7.5,2,2025-01-15,2030-01-15,30/360", "decimal, not %"),          # coupon given in percent
    ("X,100,0.05,2,15-01-2025,2030-01-15,30/360", "ISO date"),             # wrong date format
    ("X,100,0.05,3,2025-01-15,2030-01-15,30/360", "frequency"),            # impossible frequency
    ("X,100,0.05,2,2025-01-15,2030-01-15,ACT/999", "Unknown day-count"),
    ("X,-100,0.05,2,2025-01-15,2030-01-15,30/360", "face_value"),
    ("X,100,0.05,2,2030-01-15,2025-01-15,30/360", "must be after"),
    ("X,nan,0.05,2,2025-01-15,2030-01-15,30/360", "finite"),
])
def test_hostile_rows_rejected_with_line_number(tmp_path, row, message):
    p = tmp_path / "bad.csv"
    p.write_text("bond_id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count\n" + row + "\n")
    with pytest.raises(ValueError, match=message) as exc:
        load_bonds(p)
    assert "bad.csv:2" in str(exc.value)


def test_cli_reports_bad_input_without_traceback(tmp_path, capsys):
    p = tmp_path / "bad.csv"
    p.write_text("bond_id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count\n"
                 "X,100,7.5,2,2025-01-15,2030-01-15,30/360\n")
    assert main(["schedule", str(p)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:") and "Traceback" not in err
