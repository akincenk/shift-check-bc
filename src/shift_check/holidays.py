"""Statutory holidays: dates, entitlement and an average day's pay (Part 5, ss. 44-46).

Source: Employment Standards Act, RSBC 1996, c. 113, ss. 1 and 44-46, on bclaws.gov.bc.ca (current to
December 15, 2026), and the province's interpretation guidelines for ss. 40 and 44-46 on gov.bc.ca.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from fractions import Fraction

from . import esa
from .hours import DaySplit, HolidayPay, split_days, week_start
from .schedule import Shift, minutes_between

ONE_DAY = timedelta(days=1)
WINDOW = timedelta(days=esa.HOLIDAY_WINDOW_DAYS)


def _monday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=-first.weekday() % 7 + 7 * (nth - 1))


def _easter_sunday(year: int) -> date:
    """Gregorian Easter, by the anonymous (Meeus/Jones/Butcher) algorithm."""
    a, (b, c) = year % 19, divmod(year, 100)
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def statutory_holidays(year: int) -> dict[date, str]:
    """The holidays named in s. 1 by date. Empty before 2023, when today's list of 11 took effect."""
    if year < 2023:
        return {}
    canada_day = date(year, 7, 1)
    if canada_day.weekday() == 6:  # the guideline for s. 44: July 2 replaces a July 1 that is a Sunday
        canada_day += ONE_DAY
    before_may_25 = date(year, 5, 24)
    return {
        date(year, 1, 1): "New Year's Day",
        _monday(year, 2, 3): "Family Day",
        _easter_sunday(year) - 2 * ONE_DAY: "Good Friday",
        before_may_25 - timedelta(days=before_may_25.weekday()): "Victoria Day",
        canada_day: "Canada Day",
        _monday(year, 8, 1): "British Columbia Day",
        _monday(year, 9, 1): "Labour Day",
        date(year, 9, 30): "National Day for Truth and Reconciliation",
        _monday(year, 10, 2): "Thanksgiving Day",
        date(year, 11, 11): "Remembrance Day",
        date(year, 12, 25): "Christmas Day",
    }


def _between(first: date, last: date) -> dict[date, str]:
    return {
        day: name
        for year in range(first.year, last.year + 1)
        for day, name in statutory_holidays(year).items()
        if first <= day <= last
    }


def _needed_from(holiday: date) -> date:
    """The first day whose shifts matter for this holiday.

    That is the Sunday of the week with the day before the 30 days, because weekly overtime is left out of an
    average day's pay. A holiday inside the 30 days is a paid day itself, so its own 30 days count too.
    """
    start = week_start(holiday - WINDOW - ONE_DAY)  # the night shift into the first of the 30 days too
    return min([start, *(_needed_from(p) for p in _between(holiday - WINDOW, holiday - ONE_DAY))])


def _missing(shifts: list[Shift], past: list[Shift], holiday: date) -> str:
    """Why the files do not hold every shift that matters for the holiday, or "" when they seem to.

    A closed weekend and a holiday Monday at the start are not taken for missing shifts, and neither
    are up to 6 days between the history and the schedule. Days without shifts inside one file are
    taken as they are.
    """
    needed = _needed_from(holiday)
    first = min(s.day for s in shifts)
    if min(s.day for s in [*past, *shifts]) > needed + 2 * ONE_DAY:
        return f"add shifts from {needed} on with --history"
    if past and first > needed:
        last = max(s.day for s in past)
        if (first - last).days > 7:
            return f"no shifts on file between {last} and {first}"
    return ""


def _reported(shifts: list[Shift], history: list[Shift]) -> dict[date, str]:
    """The holidays the schedule is about, including one in its weeks on which nobody is scheduled."""
    first, last = min(s.day for s in shifts), max(s.day for s in shifts)
    # A schedule that ends on a Sunday has Monday to Sunday weeks; the days after it are the next schedule.
    end = last if last.weekday() == 6 else week_start(last) + 6 * ONE_DAY
    # A holiday before the first shift belongs to the previous schedule if the history reaches it.
    seen = max((s.day for s in history), default=date.min)
    return {d: n for d, n in _between(week_start(first), end).items() if d >= first or d > seen}


def _before_midnight(shift: Shift) -> int:
    midnight = datetime.combine(shift.day + ONE_DAY, time())
    return sum(minutes_between(a, min(b, midnight)) for a, b in shift.work() if a < midnight)


def holiday_pay(shifts: list[Shift], history: Iterable[Shift] = ()) -> list[HolidayPay]:
    """Each scheduled employee's entitlement for every statutory holiday the schedule is about.

    ``history`` holds the shifts worked before the schedule. Any that start on or after the first day
    of the schedule are left out, because the schedule already has them.
    """
    if not shifts:
        return []
    first = min(s.day for s in shifts)
    past = [s for s in history if s.day < first]
    reported = _reported(shifts, past)
    if not reported:
        return []
    every_day = {*reported, *(s.day for s in [*past, *shifts])}
    missing = {d: _missing(shifts, past, d) for d in _between(min(every_day), max(reported))}
    by_employee: dict[str, list[Shift]] = defaultdict(list)
    for shift in [*past, *shifts]:
        by_employee[shift.employee].append(shift)
    out = []
    for employee in sorted({s.employee for s in shifts}):
        # In date order, because a holiday can count towards the next one.
        results: dict[date, HolidayPay] = {}
        for day, name in sorted(_between(min(every_day), max(reported)).items()):
            results[day] = _one(employee, day, name, by_employee[employee], missing[day], results)
        out.extend(h for d, h in results.items() if d in reported)
    return out


def _amount_paid(split: DaySplit, on_holiday: bool, skip: int = 0) -> Fraction:
    """Pay for one day without overtime, in minutes at the regular wage, leaving out its first ``skip`` minutes."""
    total = split.regular + split.daily_ot + split.weekly_ot + split.holiday + split.double
    before_ot = min(total, esa.WEEKLY_COUNTED_PER_DAY_MIN) - split.weekly_ot
    holiday_rate = Fraction(3, 2) if on_holiday else 0
    in_order = [
        (before_ot, holiday_rate or 1),
        (split.weekly_ot, 0),
        (split.holiday - before_ot if on_holiday else split.daily_ot, holiday_rate),
        (split.double, 2 if on_holiday else 0),
    ]
    paid = Fraction()
    for length, rate in in_order:
        paid += max(length - skip, 0) * rate
        skip = max(skip - length, 0)
    return paid


def _one(
    employee: str,
    holiday: date,
    name: str,
    shifts: list[Shift],
    missing: str,
    earlier: dict[date, HolidayPay],
) -> HolidayPay:
    minutes: dict[date, int] = defaultdict(int)
    evening: dict[date, int] = defaultdict(int)  # the part of each day's shifts before midnight
    for shift in shifts:
        minutes[shift.day] += shift.minutes
        evening[shift.day] += _before_midnight(shift)
    worked = minutes.get(holiday, 0)
    window = holiday - WINDOW
    eve = window - ONE_DAY

    past_midnight = minutes.get(eve, 0) > evening[eve]
    paid_holidays = {d for d, h in earlier.items() if h.entitled}
    # "Amount paid" of s. 45(1) in minutes at the regular wage, for each day with wages in the 30 days.
    earned: dict[date, Fraction] = defaultdict(Fraction)
    for day, split in split_days(minutes, paid_holidays).items():
        if window <= day < holiday:
            earned[day] += _amount_paid(split, day in paid_holidays)
        elif day == eve and past_midnight:
            # Only the time after midnight falls inside the 30 calendar days (guideline for s. 44).
            earned[window] += _amount_paid(split, day in paid_holidays, evening[day])
    for day in paid_holidays:
        if window <= day < holiday:
            earned[day] += earlier[day].average or 0
    unsure = [h for d, h in earlier.items() if window <= d < holiday and h.entitled is not False and h.average is None]
    if past_midnight and eve in earlier and earlier[eve].entitled is None:
        unsure.append(earlier[eve])

    count, enough = len(earned), esa.HOLIDAY_MIN_DAYS
    entitled: bool | None
    average = None
    reason = ""
    first_shift = min(minutes, default=holiday)
    possible = count + sum(1 for h in unsure if h.day >= window and h.day not in earned)
    if possible < enough and not missing:
        entitled = False
        reason = f"{count} of the 30 days before it have work or pay on file, {enough} are needed"
    elif possible < enough:
        entitled, reason = None, missing
    elif first_shift > window:
        entitled = None
        reason = f"first shift on file is {first_shift}; entitled only if employed since {window}"
        if missing:
            reason += f"; {missing}"
    elif count < enough:
        entitled, reason = None, f"depends on {unsure[0].name}: {unsure[0].reason}"
    else:
        entitled = True
        if missing:
            reason = missing
        elif unsure:
            reason = f"depends on {unsure[0].name}: {unsure[0].reason}"
        else:
            average = sum(earned.values(), Fraction()) / count
    return HolidayPay(employee, holiday, name, worked, entitled, reason, average)
