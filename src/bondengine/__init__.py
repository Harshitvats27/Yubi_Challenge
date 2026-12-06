"""bondengine: a deterministic, high-precision fixed-rate bond pricing engine."""

from .calendar import BusinessCalendar, BusinessDayConvention, get_calendar
from .daycount import DayCount, year_fraction
from .instrument import Bond, BondValidationError
from .pricer import PriceResult, accrued_interest, price_from_yield
from .risk import RiskResult, risk
from .schedule import CashFlow, coupon_period_containing, future_cash_flows, generate_schedule
from .solver import YieldSolveError, yield_from_price

__version__ = "0.3.0"

__all__ = [
    "Bond", "BondValidationError", "BusinessCalendar", "BusinessDayConvention", "CashFlow",
    "DayCount", "coupon_period_containing", "future_cash_flows", "generate_schedule",
    "get_calendar", "year_fraction",
    "PriceResult", "RiskResult", "YieldSolveError", "accrued_interest", "price_from_yield", "risk",
    "yield_from_price",
]
