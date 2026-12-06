"""Loaders accept real-world CSV quirks (Excel BOM, header case, synonyms, blank lines)
and still reject bad values with file:line errors."""

from datetime import date

import pytest

from bondengine.curve import load_curve
from bondengine.demand import load_demand
from bondengine.loader import load_bonds
from bondengine.quotes import load_quotes

BOND_ROW = "X,100,0.075,2,2025-01-01,2030-01-01,30/360"
BOND_HDR = "bond_id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count"


def _write(tmp_path, text, name="f.csv", bom=False, crlf=False):
    p = tmp_path / name
    if crlf:
        text = text.replace("\n", "\r\n")
    p.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode())
    return p


def test_bom_is_ignored(tmp_path):
    p = _write(tmp_path, f"{BOND_HDR}\n{BOND_ROW}\n", bom=True)
    assert load_bonds(p)[0].bond_id == "X"


def test_crlf_and_blank_lines(tmp_path):
    p = _write(tmp_path, f"{BOND_HDR}\n{BOND_ROW}\n\n\n", crlf=True)
    assert len(load_bonds(p)) == 1


def test_header_case_and_spacing(tmp_path):
    p = _write(tmp_path, "Bond ID, Face-Value ,COUPON_RATE,Frequency,Issue_Date,Maturity Date,Day_Count\n" + BOND_ROW + "\n")
    assert load_bonds(p)[0].face_value == 100


def test_bond_synonyms(tmp_path):
    p = _write(tmp_path, "ISIN,Par,Coupon,Freq,Issue,Maturity,DayCount\n" + BOND_ROW + "\n")
    b = load_bonds(p)[0]
    assert (b.bond_id, b.frequency, b.coupon_rate) == ("X", 2, 0.075)


def test_synonym_does_not_bypass_validation(tmp_path):
    p = _write(tmp_path, "ISIN,Par,Coupon,Freq,Issue,Maturity,DayCount\nX,100,7.5,2,2025-01-01,2030-01-01,30/360\n")
    with pytest.raises(ValueError, match=r"f\.csv:2.*decimal"):
        load_bonds(p)


def test_missing_column_still_reported(tmp_path):
    p = _write(tmp_path, "bond_id,face_value\nX,100\n")
    with pytest.raises(ValueError, match="missing columns"):
        load_bonds(p)


def test_ambiguous_duplicate_headers_rejected(tmp_path):
    p = _write(tmp_path, "bond_id,settlement_date,yield,ytm\nX,2026-01-02,0.05,0.06\n")
    with pytest.raises(ValueError, match="more than once"):
        load_quotes(p)


def test_quotes_synonyms_and_bom(tmp_path):
    p = _write(tmp_path, "Bond_ID,Settlement,YTM,Price\nX,2026-01-02,0.05,\nY,2026-01-02,,99.5\n", bom=True)
    q = load_quotes(p)
    assert (q[0].ytm, q[0].clean_price, q[0].settlement) == (0.05, None, date(2026, 1, 2))
    assert (q[1].ytm, q[1].clean_price) == (None, 99.5)


def test_quotes_need_exactly_one_value(tmp_path):
    p = _write(tmp_path, "bond_id,settlement_date,yield,clean_price\nX,2026-01-02,0.05,99\n")
    with pytest.raises(ValueError, match=r"f\.csv:2"):
        load_quotes(p)


def test_empty_file(tmp_path):
    with pytest.raises(ValueError, match="empty"):
        load_bonds(_write(tmp_path, ""))


def test_curve_and_demand_synonyms(tmp_path):
    c = load_curve(_write(tmp_path, "Tenor,Zero\n1,0.05\n5,0.06\n", name="c.csv", bom=True))
    assert c.rate(3) > 0.05
    d = load_demand(_write(tmp_path, "ISIN,Px,Qty\nX,99,10\nX,100,8\n", name="d.csv"))
    assert d["X"] == [(99.0, 10.0), (100.0, 8.0)]
