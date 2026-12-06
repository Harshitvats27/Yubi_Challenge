import math

import pytest

from bondengine.demand import fit_demand, load_demand, yield_demand_elasticity
from bondengine.risk import RiskResult


def pts(e, a=1000.0, prices=(98.0, 99.0, 100.0, 101.5)):
    return [(p, a * (p / 100) ** e) for p in prices]


@pytest.mark.parametrize("e", [-0.4, -1.0, -3.5, -25.0, 0.7])
def test_recovers_constant_elasticity_exactly(e):
    f = fit_demand("X", pts(e))
    assert f.elasticity == pytest.approx(e, abs=1e-9) and f.r2 == pytest.approx(1.0, abs=1e-12)
    assert f.demand_at(100.0) == pytest.approx(1000.0, rel=1e-9)


def test_arc_elasticity_midpoint_formula():
    f = fit_demand("X", [(100.0, 1000.0), (101.0, 900.0)])
    assert f.arcs[0][2] == pytest.approx(((-100) / 950) / (1 / 100.5))


def test_kind_classification():
    assert fit_demand("X", pts(-3)).kind == "elastic"
    assert fit_demand("X", pts(-0.4)).kind == "inelastic"
    assert fit_demand("X", pts(-1)).kind == "unit"


def test_order_of_observations_does_not_matter():
    a = fit_demand("X", pts(-2.2))
    b = fit_demand("X", list(reversed(pts(-2.2))))
    assert a.elasticity == b.elasticity and a.arcs == b.arcs


def test_flat_demand_has_zero_elasticity():
    assert fit_demand("X", [(99.0, 500.0), (100.0, 500.0), (101.0, 500.0)]).elasticity == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("bad", [[(100.0, 10.0)], [(100.0, 10.0), (100.0, 20.0)], [(100.0, 10.0), (-1.0, 5.0)],
                                 [(100.0, 10.0), (101.0, 0.0)], [(100.0, 10.0), (float("nan"), 5.0)]])
def test_bad_points_rejected(bad):
    with pytest.raises(ValueError):
        fit_demand("X", bad)


def test_yield_elasticity_chain_rule():
    r = RiskResult(100.0, 4.0, 3.9, 20.0, 0.039, -3.9 * 0.07)
    assert yield_demand_elasticity(fit_demand("X", pts(-2.0)), r) == pytest.approx(-2.0 * -3.9 * 0.07, abs=1e-9)


def test_load_demand_errors_cite_line(tmp_path):
    p = tmp_path / "d.csv"
    p.write_text("bond_id,price,quantity\nA,100,5\nA,abc,6\n")
    with pytest.raises(ValueError, match=r"d\.csv:3"):
        load_demand(p)
    p.write_text("bond_id,price,quantity\nA,100,5\nA,101,4\nB,99,9\nB,98,12\n")
    assert sorted(load_demand(p)) == ["A", "B"]
