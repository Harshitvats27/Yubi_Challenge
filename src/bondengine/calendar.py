"""Business-day calendar and date-roll rules.

Coupons are due on scheduled dates, but money only moves on business days.
When a scheduled date falls on a weekend or holiday, the payment date is
rolled according to the bond's business-day convention.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"  # following, unless that crosses into next month
    PRECEDING = "PRECEDING"

    @classmethod
    def parse(cls, text: str) -> "BusinessDayConvention":
        key = text.strip().upper().replace(" ", "_").replace("-", "_")
        aliases = {"F": "FOLLOWING", "MF": "MODIFIED_FOLLOWING", "P": "PRECEDING", "U": "UNADJUSTED",
                   "MODFOLLOWING": "MODIFIED_FOLLOWING", "NONE": "UNADJUSTED"}
        key = aliases.get(key, key)
        try:
            return cls(key)
        except ValueError:
            raise ValueError(f"Unknown business-day convention: {text!r}") from None


@dataclass(frozen=True)
class BusinessCalendar:
    """Weekends (Sat/Sun) plus an explicit holiday list."""

    name: str = "WEEKENDS_ONLY"
    holidays: frozenset[date] = field(default_factory=frozenset)

    def is_business_day(self, d: date) -> bool:
        return d.weekday() < 5 and d not in self.holidays

    def _step(self, d: date, direction: int) -> date:
        while not self.is_business_day(d):
            d += timedelta(days=direction)
        return d

    def adjust(self, d: date, convention: BusinessDayConvention) -> date:
        if convention is BusinessDayConvention.UNADJUSTED:
            return d
        if convention is BusinessDayConvention.FOLLOWING:
            return self._step(d, +1)
        if convention is BusinessDayConvention.PRECEDING:
            return self._step(d, -1)
        if convention is BusinessDayConvention.MODIFIED_FOLLOWING:
            rolled = self._step(d, +1)
            return rolled if rolled.month == d.month else self._step(d, -1)
        raise ValueError(f"Unsupported convention {convention}")


# A small illustrative calendar. A production engine would load the official
# exchange/RBI holiday list for each year from a data file.
INDIA_SAMPLE_HOLIDAYS = frozenset({
    date(2026, 1, 26),   # Republic Day
    date(2026, 8, 15),   # Independence Day (Saturday in 2026, harmless)
    date(2026, 10, 2),   # Gandhi Jayanti
    date(2027, 1, 26),
    date(2027, 8, 15),
    date(2027, 10, 2),
})

CALENDARS: dict[str, BusinessCalendar] = {
    "WEEKENDS_ONLY": BusinessCalendar(),
    "INDIA_SAMPLE": BusinessCalendar("INDIA_SAMPLE", INDIA_SAMPLE_HOLIDAYS),
}


def get_calendar(name: str) -> BusinessCalendar:
    try:
        return CALENDARS[name.strip().upper()]
    except KeyError:
        raise ValueError(f"Unknown calendar {name!r}; known: {sorted(CALENDARS)}") from None
