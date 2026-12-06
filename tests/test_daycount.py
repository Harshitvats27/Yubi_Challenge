from datetime import date

import pytest

from bondengine.daycount import DayCount, year_fraction

D = date


class TestThirty360:
    def test_full_year_is_exactly_one(self):
        assert year_fraction(D(2025, 1, 15), D(2026, 1, 15), DayCount.THIRTY_360) == 1.0

    def test_half_year_is_exactly_half(self):
        assert year_fraction(D(2025, 1, 15), D(2025, 7, 15), DayCount.THIRTY_360) == 0.5

    def test_31st_to_31st_counts_as_30_days_per_month(self):
        # 31 Jan -> 31 Mar: D1 31->30, D2 31->30 because D1 is 30 => 60 days
        assert year_fraction(D(2025, 1, 31), D(2025, 3, 31), DayCount.THIRTY_360) == 60 / 360

    def test_bond_basis_keeps_d2_31_when_d1_below_30(self):
        # 15 Jan -> 31 Jan: D1=15 so D2 stays 31 => 16 days (differs from 30E/360)
        assert year_fraction(D(2025, 1, 15), D(2025, 1, 31), DayCount.THIRTY_360) == 16 / 360
        assert year_fraction(D(2025, 1, 15), D(2025, 1, 31), DayCount.THIRTY_E_360) == 15 / 360

    def test_february_end_is_not_treated_as_30(self):
        # Bond basis has no February rule: 28 Feb -> 31 Mar = 33 days
        assert year_fraction(D(2025, 2, 28), D(2025, 3, 31), DayCount.THIRTY_360) == 33 / 360


class TestActual:
    def test_act_360(self):
        assert year_fraction(D(2025, 1, 1), D(2025, 4, 1), DayCount.ACT_360) == 90 / 360

    def test_act_365f_ignores_leap_years(self):
        assert year_fraction(D(2024, 1, 1), D(2025, 1, 1), DayCount.ACT_365F) == 366 / 365

    def test_act_act_isda_full_leap_year_is_one(self):
        assert year_fraction(D(2024, 1, 1), D(2025, 1, 1), DayCount.ACT_ACT_ISDA) == 1.0

    def test_act_act_isda_splits_across_years(self):
        # ISDA 2006 worked example: 1 Nov 2003 -> 1 May 2004
        yf = year_fraction(D(2003, 11, 1), D(2004, 5, 1), DayCount.ACT_ACT_ISDA)
        assert yf == pytest.approx(61 / 365 + 121 / 366, abs=1e-15)

    def test_act_act_icma_full_period_is_one_over_frequency(self):
        yf = year_fraction(D(2025, 2, 15), D(2025, 8, 15), DayCount.ACT_ACT_ICMA,
                           ref_start=D(2025, 2, 15), ref_end=D(2025, 8, 15), frequency=2)
        assert yf == 0.5

    def test_act_act_icma_partial_period(self):
        # 30 of 181 days in a semiannual period
        yf = year_fraction(D(2025, 2, 15), D(2025, 3, 17), DayCount.ACT_ACT_ICMA,
                           ref_start=D(2025, 2, 15), ref_end=D(2025, 8, 15), frequency=2)
        assert yf == pytest.approx(30 / (2 * 181), abs=1e-15)

    def test_act_act_icma_requires_reference_period(self):
        with pytest.raises(ValueError, match="ICMA"):
            year_fraction(D(2025, 1, 1), D(2025, 2, 1), DayCount.ACT_ACT_ICMA)


class TestGeneral:
    @pytest.mark.parametrize("conv", [c for c in DayCount if c is not DayCount.ACT_ACT_ICMA])
    def test_same_date_is_zero(self, conv):
        assert year_fraction(D(2025, 5, 5), D(2025, 5, 5), conv) == 0.0

    @pytest.mark.parametrize("conv", list(DayCount))
    def test_reversed_dates_rejected(self, conv):
        with pytest.raises(ValueError):
            year_fraction(D(2025, 5, 5), D(2025, 5, 4), conv,
                          ref_start=D(2025, 1, 1), ref_end=D(2025, 7, 1), frequency=2)

    @pytest.mark.parametrize("text,expected", [
        ("30/360", DayCount.THIRTY_360), ("act/365", DayCount.ACT_365F),
        ("ACT/ACT", DayCount.ACT_ACT_ICMA), ("Act/Act-ISDA", DayCount.ACT_ACT_ISDA),
        (" 30E/360 ", DayCount.THIRTY_E_360),
    ])
    def test_parse_aliases(self, text, expected):
        assert DayCount.parse(text) is expected

    def test_parse_unknown(self):
        with pytest.raises(ValueError, match="Unknown day-count"):
            DayCount.parse("ACT/999")
