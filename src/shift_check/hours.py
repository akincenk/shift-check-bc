"""Daily and weekly hours, overtime split and gross pay under ss. 35, 40, 45 and 46."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from . import esa
from .schedule import Shift, worked_before


def week_start(day: date) -> date:
    """The Sunday that starts the overtime week containing ``day`` (s. 1, "week" (a))."""
    return day - timedelta(days=(day.weekday() + 1) % 7)


@dataclass(frozen=True)
class HolidayPay:
    """One employee's entitlement for one statutory holiday (ss. 44-46)."""

    employee: str
    day: date
    name: str
    minutes: int  # worked on the holiday, by shifts that start on it
    entitled: bool | None  # None when the shifts on file cannot tell
    reason: str = ""  # why entitled is not True, or why the average is missing
    average: Fraction | None = None  # an average day's pay, in minutes at the regular wage

    def amount(self, wage: Decimal) -> Decimal | None:
        """An average day's pay in dollars (s. 45(1))."""
        if self.average is None:
            return None
        return _money(self.average, wage)


@dataclass
class Week:
    employee: str
    start: date  # a Sunday
    minutes: int = 0
    regular: int = 0
    time_and_half: int = 0  # daily over 8 up to 12, weekly over 40, and statutory holidays up to 12
    double: int = 0  # daily over 12
    daily_ot: int = 0  # part of time_and_half that comes from the daily rule
    weekly_ot: int = 0  # part of time_and_half that comes from the weekly rule
    holiday: int = 0  # part of time_and_half that comes from work on a statutory holiday
    pay: Decimal | None = None  # includes holiday_pay
    holiday_pay: Decimal | None = None  # an average day's pay for each statutory holiday in the week


@dataclass(frozen=True)
class DaySplit:
    regular: int
    daily_ot: int
    weekly_ot: int
    holiday: int
    double: int


def split_days(minutes: dict[date, int], holidays: Iterable[date] = ()) -> dict[date, DaySplit]:
    """Split one employee's minutes per day by rate. ``holidays`` are statutory holidays they are entitled to.

    Weekly overtime falls on the hours that go past 40, in date order. Work on a statutory holiday
    counts towards the 40, but an hour that is both holiday work and weekly overtime is paid at time
    and a half once (guideline for s. 40).
    """
    holidays = set(holidays)
    counted: dict[date, int] = defaultdict(int)  # by week
    out = {}
    for day, total in sorted(minutes.items()):
        week = week_start(day)
        first_8 = min(total, esa.WEEKLY_COUNTED_PER_DAY_MIN)
        over_40 = min(max(counted[week] + first_8 - esa.WEEKLY_OT_MIN, 0), first_8)
        counted[week] += first_8
        up_to_12 = min(total, esa.DAILY_DOUBLE_MIN)
        double = total - up_to_12
        if day in holidays:
            out[day] = DaySplit(0, 0, over_40, up_to_12 - over_40, double)
        else:
            out[day] = DaySplit(first_8 - over_40, up_to_12 - first_8, over_40, 0, double)
    return out


def weeks(
    shifts: list[Shift],
    wages: dict[str, str] | None = None,
    holidays: Iterable[HolidayPay] = (),
    history: Iterable[Shift] = (),
) -> list[Week]:
    """One summary per employee and overtime week, in employee and date order.

    With ``holidays``, work on a holiday the employee is entitled to is paid under s. 46, and an
    average day's pay is added to the gross pay where it is known.

    Shifts in ``history`` that start before the schedule count towards the 40 hours of their week. Their own
    hours and pay are not in the summary.
    """
    entitled = [h for h in holidays if h.entitled]
    minutes: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for shift in [*worked_before(shifts, history), *shifts]:
        minutes[shift.employee][shift.day] += shift.minutes
    scheduled = {(s.employee, s.day) for s in shifts}
    result: dict[tuple[str, date], Week] = {}
    for employee, by_day in minutes.items():
        for day, split in split_days(by_day, {h.day for h in entitled if h.employee == employee}).items():
            if (employee, day) not in scheduled:
                continue
            start = week_start(day)
            week = result.setdefault((employee, start), Week(employee, start))
            week.minutes += by_day[day]
            week.regular += split.regular
            week.daily_ot += split.daily_ot
            week.weekly_ot += split.weekly_ot
            week.holiday += split.holiday
            week.double += split.double
    for h in entitled:
        start = week_start(h.day)
        week = result.setdefault((h.employee, start), Week(h.employee, start))
        if wages and h.employee in wages and h.average is not None:
            week.holiday_pay = (week.holiday_pay or Decimal(0)) + h.amount(Decimal(wages[h.employee]))
    for week in result.values():
        week.time_and_half = week.daily_ot + week.weekly_ot + week.holiday
        if wages and week.employee in wages:
            week.pay = gross_pay(week, Decimal(wages[week.employee])) + (week.holiday_pay or 0)
    return [result[k] for k in sorted(result)]


def _money(minutes: Fraction, wage: Decimal) -> Decimal:
    exact = minutes / 60 * Fraction(wage)
    return (Decimal(exact.numerator) / exact.denominator).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def gross_pay(week: Week, wage: Decimal) -> Decimal:
    """Pay for the hours worked in the week, without the average day's pay for a statutory holiday."""
    return _money(week.regular + Fraction(3, 2) * week.time_and_half + 2 * week.double, wage)


def hm(minutes: int) -> str:
    """Minutes as ``7 h 30 min``."""
    h, m = divmod(minutes, 60)
    return f"{h} h {m:02d} min" if m else f"{h} h"
