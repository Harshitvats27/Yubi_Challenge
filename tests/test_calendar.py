from datetime import date

import pytest

from bondengine.calendar import BusinessDayConvention as BDC, get_calendar

D = date
WEEKENDS = get_calendar("WEEKENDS_ONLY")
INDIA = get_calendar("INDIA_SAMPLE")


def test_weekday_is_business_day():
    assert WEEKENDS.is_business_day(D(2026, 12, 4))  # Friday


def test_weekend_is_not_business_day():
    assert not WEEKENDS.is_business_day(D(2026, 12, 5))  # Saturday
    assert not WEEKENDS.is_business_day(D(2026, 12, 6))  # Sunday


def test_holiday_is_not_business_day():
    assert not INDIA.is_business_day(D(2026, 1, 26))  # Republic Day, a Monday
    assert WEEKENDS.is_business_day(D(2026, 1, 26))


def test_following_rolls_saturday_to_monday():
    assert WEEKENDS.adjust(D(2026, 12, 5), BDC.FOLLOWING) == D(2026, 12, 7)


def test_following_skips_holiday_after_weekend():
    # Sat 24 Jan 2026 -> Sun -> Mon 26 Jan is Republic Day -> Tue 27 Jan
    assert INDIA.adjust(D(2026, 1, 24), BDC.FOLLOWING) == D(2026, 1, 27)


def test_preceding_rolls_back_to_friday():
    assert WEEKENDS.adjust(D(2026, 12, 6), BDC.PRECEDING) == D(2026, 12, 4)


def test_modified_following_stays_in_month():
    # Sat 31 Oct 2026: following = Mon 2 Nov (next month) so roll back to Fri 30 Oct
    assert WEEKENDS.adjust(D(2026, 10, 31), BDC.MODIFIED_FOLLOWING) == D(2026, 10, 30)
    assert WEEKENDS.adjust(D(2026, 10, 31), BDC.FOLLOWING) == D(2026, 11, 2)


def test_modified_following_same_as_following_mid_month():
    assert WEEKENDS.adjust(D(2026, 12, 5), BDC.MODIFIED_FOLLOWING) == D(2026, 12, 7)


@pytest.mark.parametrize("conv", list(BDC))
def test_business_day_is_never_moved(conv):
    assert WEEKENDS.adjust(D(2026, 12, 2), conv) == D(2026, 12, 2)


def test_unadjusted_keeps_weekend():
    assert WEEKENDS.adjust(D(2026, 12, 5), BDC.UNADJUSTED) == D(2026, 12, 5)


def test_unknown_calendar():
    with pytest.raises(ValueError, match="Unknown calendar"):
        get_calendar("MARS")


@pytest.mark.parametrize("text,expected", [("MF", BDC.MODIFIED_FOLLOWING), ("following", BDC.FOLLOWING),
                                           ("Modified-Following", BDC.MODIFIED_FOLLOWING), ("none", BDC.UNADJUSTED)])
def test_parse(text, expected):
    assert BDC.parse(text) is expected
