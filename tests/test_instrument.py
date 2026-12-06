from datetime import date

import pytest

from bondengine import Bond, BondValidationError, DayCount
from bondengine.loader import load_bonds


def make(**overrides):
    fields = dict(bond_id="B1", face_value=100.0, coupon_rate=0.08, frequency=2,
                  issue_date=date(2025, 1, 15), maturity_date=date(2030, 1, 15),
                  day_count=DayCount.THIRTY_360)
    fields.update(overrides)
    return Bond(**fields)


def test_valid_bond():
    b = make()
    assert b.coupon_amount == 4.0
    assert b.redemption_amount == 100.0
    assert not b.is_zero_coupon


def test_bond_is_immutable():
    with pytest.raises(AttributeError):
        make().coupon_rate = 0.1


@pytest.mark.parametrize("overrides,message", [
    (dict(face_value=0), "face_value must be > 0"),
    (dict(face_value=-100), "face_value must be > 0"),
    (dict(face_value=float("nan")), "finite"),
    (dict(face_value=float("inf")), "finite"),
    (dict(coupon_rate=-0.01), "coupon_rate"),
    (dict(coupon_rate=8.0), "decimal, not %"),
    (dict(frequency=3), "frequency"),
    (dict(maturity_date=date(2025, 1, 15)), "must be after"),
    (dict(maturity_date=date(2024, 1, 15)), "must be after"),
    (dict(bond_id="  "), "bond_id"),
    (dict(redemption=0), "redemption"),
    (dict(day_count="30/360"), "day_count"),
])
def test_invalid_bonds_rejected(overrides, message):
    with pytest.raises(BondValidationError, match=message):
        make(**overrides)


def test_all_errors_reported_together():
    with pytest.raises(BondValidationError) as exc:
        make(face_value=-1, frequency=5)
    assert "face_value" in str(exc.value) and "frequency" in str(exc.value)


def test_sample_csv_loads():
    bonds = load_bonds("data/sample_bonds.csv")
    assert len(bonds) == 12
    assert len({b.bond_id for b in bonds}) == 12


def test_csv_error_names_the_line(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("bond_id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count\n"
                 "OK,100,0.05,2,2025-01-01,2030-01-01,30/360\n"
                 "BAD,100,0.05,7,2025-01-01,2030-01-01,30/360\n")
    with pytest.raises(ValueError, match=r"bad.csv:3"):
        load_bonds(p)


def test_csv_missing_column(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("bond_id,face_value\nX,100\n")
    with pytest.raises(ValueError, match="missing columns"):
        load_bonds(p)


def test_csv_duplicate_ids(tmp_path):
    p = tmp_path / "dup.csv"
    row = "X,100,0.05,2,2025-01-01,2030-01-01,30/360\n"
    p.write_text("bond_id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count\n" + row + row)
    with pytest.raises(ValueError, match="duplicate"):
        load_bonds(p)
