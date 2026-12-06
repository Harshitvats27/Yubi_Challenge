import json

import pytest

from bondengine.cli import main
from bondengine.quotes import load_quotes


def test_schedule_command(capsys):
    assert main(["schedule", "data/sample_bonds.csv", "--bond", "GSEC-2030"]) == 0
    assert "GSEC-2030" in capsys.readouterr().out


def test_price_command_json_round_trips(capsys):
    assert main(["price", "data/sample_bonds.csv", "data/sample_quotes.csv", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 12
    by_id = {r["bond_id"]: r for r in rows}
    assert by_id["UST-2031"]["dirty_price"] == pytest.approx(100.5879896671, abs=1e-9)
    assert by_id["GSEC-2035-EOM"]["clean_price"] == pytest.approx(99.85, abs=1e-9)
    for r in rows:
        assert r["dirty_price"] == pytest.approx(r["clean_price"] + r["accrued"], abs=1e-9)


def test_price_command_is_deterministic(capsys):
    main(["price", "data/sample_bonds.csv", "data/sample_quotes.csv", "--json"])
    first = capsys.readouterr().out
    main(["price", "data/sample_bonds.csv", "data/sample_quotes.csv", "--json"])
    assert capsys.readouterr().out == first


def test_quote_needs_exactly_one_input(tmp_path):
    p = tmp_path / "q.csv"
    p.write_text("bond_id,settlement_date,yield,clean_price\nX,2026-12-07,0.05,99\n")
    with pytest.raises(ValueError, match="exactly one"):
        load_quotes(p)


def test_unknown_bond_gives_clean_error(tmp_path, capsys):
    p = tmp_path / "q.csv"
    p.write_text("bond_id,settlement_date,yield,clean_price\nNOPE,2026-12-07,0.05,\n")
    assert main(["price", "data/sample_bonds.csv", str(p)]) == 2
    assert "unknown bond" in capsys.readouterr().err
