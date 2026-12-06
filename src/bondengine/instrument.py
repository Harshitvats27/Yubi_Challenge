"""The Bond: an immutable, validated term sheet.

Validation lives here so that bad input fails loudly at the edge of the
system instead of producing a silently wrong price later.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from .calendar import BusinessDayConvention
from .daycount import DayCount

ALLOWED_FREQUENCIES = (1, 2, 4, 12)
COUPON_BASES = ("AUTO", "FIXED", "ACCRUAL")
DISCOUNT_ON = ("PAYMENT", "SCHEDULED")


class BondValidationError(ValueError):
    """Raised when a term sheet is internally inconsistent."""


@dataclass(frozen=True)
class Bond:
    bond_id: str
    face_value: float
    coupon_rate: float              # annual, as a decimal: 0.08 means 8%
    frequency: int                  # coupons per year: 1, 2, 4 or 12
    issue_date: date
    maturity_date: date
    day_count: DayCount
    business_day: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar: str = "WEEKENDS_ONLY"
    redemption: float = 100.0       # % of face repaid at maturity
    yield_frequency: int | None = None   # yield compounding per year; None = coupon frequency
    coupon_basis: str = "AUTO"      # FIXED: C/f per regular period; ACCRUAL: rate x year fraction; AUTO: ACCRUAL only for ACT/360
    discount_on: str = "PAYMENT"    # PAYMENT: discount at business-day-adjusted dates; SCHEDULED: at coupon dates

    def __post_init__(self) -> None:
        errors: list[str] = []
        if not self.bond_id or not self.bond_id.strip():
            errors.append("bond_id must be non-empty")
        for name in ("face_value", "coupon_rate", "redemption"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
                errors.append(f"{name} must be a finite number, got {value!r}")
        if not errors:
            if self.face_value <= 0:
                errors.append(f"face_value must be > 0, got {self.face_value}")
            if not 0 <= self.coupon_rate <= 1:
                errors.append(f"coupon_rate must be within [0, 1] (decimal, not %), got {self.coupon_rate}")
            if self.redemption <= 0:
                errors.append(f"redemption must be > 0, got {self.redemption}")
        if self.frequency not in ALLOWED_FREQUENCIES:
            errors.append(f"frequency must be one of {ALLOWED_FREQUENCIES}, got {self.frequency}")
        if self.yield_frequency is not None and self.yield_frequency not in ALLOWED_FREQUENCIES:
            errors.append(f"yield_frequency must be one of {ALLOWED_FREQUENCIES} or empty, got {self.yield_frequency}")
        if self.coupon_basis not in COUPON_BASES:
            errors.append(f"coupon_basis must be one of {COUPON_BASES}, got {self.coupon_basis!r}")
        if self.discount_on not in DISCOUNT_ON:
            errors.append(f"discount_on must be one of {DISCOUNT_ON}, got {self.discount_on!r}")
        if not isinstance(self.issue_date, date) or not isinstance(self.maturity_date, date):
            errors.append("issue_date and maturity_date must be dates")
        elif self.maturity_date <= self.issue_date:
            errors.append(f"maturity_date {self.maturity_date} must be after issue_date {self.issue_date}")
        if not isinstance(self.day_count, DayCount):
            errors.append(f"day_count must be a DayCount, got {self.day_count!r}")
        if not isinstance(self.business_day, BusinessDayConvention):
            errors.append(f"business_day must be a BusinessDayConvention, got {self.business_day!r}")
        if errors:
            raise BondValidationError(f"Bond {self.bond_id!r}: " + "; ".join(errors))

    @property
    def coupon_amount(self) -> float:
        """Regular coupon paid each period."""
        return self.face_value * self.coupon_rate / self.frequency

    @property
    def compounding(self) -> int:
        return self.yield_frequency or self.frequency

    @property
    def fixed_coupon(self) -> bool:
        if self.coupon_basis == "AUTO":
            return self.day_count is not DayCount.ACT_360
        return self.coupon_basis == "FIXED"

    @property
    def redemption_amount(self) -> float:
        return self.face_value * self.redemption / 100.0

    @property
    def is_zero_coupon(self) -> bool:
        return self.coupon_rate == 0
