"""Rule checks for a schedule. Each finding names the section of the Act it comes from.

Two kinds of finding:

- ``violation``: the schedule breaks a rule and should be changed (meal breaks, split shifts,
  rest between shifts, minimum wage).
- ``pay``: the schedule is allowed but costs extra or has a pay floor (missing weekly rest is paid
  at time and a half, a short shift is paid at least 2 hours, statutory holidays).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from . import esa
from .holidays import holiday_pay
from .hours import HolidayPay, hm
from .schedule import Shift, minutes_between, worked_before


@dataclass(frozen=True)
class Finding:
    kind: str  # violation or pay
    rule: str  # short code, e.g. meal-break
    section: str  # e.g. "s. 32"
    employee: str
    day: date
    message: str


def _groups(shifts: list[Shift]) -> list[list[Shift]]:
    """Split shifts: parts on the same day with less than 8 hours between them form one group.

    The Act does not define a split shift. Here a gap of 8 hours or more makes two separate shifts,
    because s. 36(2) is then met; a shorter gap on the same day makes the parts one split shift.
    """
    groups: list[list[Shift]] = []
    for shift in sorted(shifts, key=lambda s: (s.employee, s.start)):
        prev = groups[-1][-1] if groups else None
        if (
            prev is not None
            and prev.employee == shift.employee
            and prev.day == shift.day
            and minutes_between(prev.end, shift.start) < esa.REST_BETWEEN_SHIFTS_MIN
        ):
            groups[-1].append(shift)
        else:
            groups.append([shift])
    return groups


def meal_breaks(shifts: list[Shift]) -> list[Finding]:
    """s. 32: no more than 5 consecutive hours without a meal break of at least 30 minutes.

    Breaks shorter than 30 minutes are not meal breaks and do not restart the count.
    """
    out = []
    for shift in shifts:
        meals = [b for b in shift.breaks if minutes_between(*b) >= esa.MEAL_BREAK_MIN]
        edges = [shift.start, *[x for b in meals for x in b], shift.end]
        stretches = [minutes_between(edges[i], edges[i + 1]) for i in range(0, len(edges), 2)]
        longest = max(stretches)
        if longest > esa.MEAL_BREAK_AFTER_MIN:
            out.append(
                Finding(
                    "violation",
                    "meal-break",
                    "s. 32",
                    shift.employee,
                    shift.day,
                    f"{shift.start:%H:%M}-{shift.end:%H:%M}: {hm(longest)} without a meal break "
                    f"of at least {esa.MEAL_BREAK_MIN} min (limit 5 h)",
                )
            )
    return out


def split_shifts(shifts: list[Shift]) -> list[Finding]:
    """s. 33: a split shift must be completed within 12 hours of starting work."""
    out = []
    for group in _groups(shifts):
        if len(group) < 2:
            continue
        span = minutes_between(group[0].start, group[-1].end)
        if span > esa.SPLIT_SHIFT_SPAN_MIN:
            out.append(
                Finding(
                    "violation",
                    "split-shift",
                    "s. 33",
                    group[0].employee,
                    group[0].day,
                    f"split shift {group[0].start:%H:%M} to {group[-1].end:%H:%M} spans {hm(span)} (limit 12 h)",
                )
            )
    return out


def rest_between_shifts(shifts: list[Shift], history: Iterable[Shift] = ()) -> list[Finding]:
    """s. 36(2): at least 8 consecutive hours free between shifts (not applied in an emergency).

    The first shift of the schedule is compared with the last one in ``history``.
    """
    out = []
    past = worked_before(shifts, history)
    groups = _groups([*past, *shifts])
    scheduled = {s.day for s in shifts}
    for a, b in zip(groups, groups[1:], strict=False):
        if a[0].employee != b[0].employee or b[0].day not in scheduled:
            continue
        gap = minutes_between(a[-1].end, b[0].start)
        if gap < esa.REST_BETWEEN_SHIFTS_MIN:
            if gap < 0:  # only across the two files; overlaps inside one file are refused
                message = f"starts {b[0].start:%a %H:%M}, before the previous shift ends {a[-1].end:%a %H:%M}"
            else:
                message = f"only {hm(gap)} free between {a[-1].end:%a %H:%M} and {b[0].start:%a %H:%M} (needs 8 h)"
            out.append(
                Finding(
                    "violation",
                    "rest-between-shifts",
                    "s. 36(2)",
                    b[0].employee,
                    b[0].day,
                    message,
                )
            )
    return out


WEEK_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _longest_free(shifts: list[Shift], w_start: datetime, w_end: datetime) -> int:
    """Longest run of minutes inside [w_start, w_end) not covered by a shift. Time outside the files is free."""
    cursor, longest = w_start, 0
    for shift in sorted(shifts, key=lambda s: s.start):
        if shift.end <= w_start or shift.start >= w_end:
            continue
        longest = max(longest, minutes_between(cursor, max(cursor, shift.start)))
        cursor = max(cursor, shift.end)
    return max(longest, minutes_between(cursor, w_end) if cursor < w_end else 0)


def weekly_rest(shifts: list[Shift], week: str = "sunday", history: Iterable[Shift] = ()) -> list[Finding]:
    """s. 36(1): 32 consecutive hours free each week, or time and a half for work in that period.

    For s. 36 the Act lets a week start on any day (s. 1, "week" (c)), so ``week`` is the start day,
    Sunday by default. A shift that runs into the week from the week before counts, cut at the edge.
    ``week="rolling"`` checks every 7 days starting at midnight within the schedule and reports the
    worst one per person. Shifts in ``history`` count in every week that also has work from the schedule;
    the rolling weeks then start up to 6 days before the person's first scheduled shift.
    """
    past = worked_before(shifts, history)
    by_employee: dict[str, list[Shift]] = defaultdict(list)
    for shift in [*past, *shifts]:
        by_employee[shift.employee].append(shift)
    if week == "rolling":
        return _weekly_rest_rolling(shifts, past, by_employee)
    first_day = WEEK_DAYS.index(week)
    scheduled_weeks: set[tuple[str, date]] = set()
    for shift in shifts:
        last = (shift.end - timedelta(minutes=1)).date()
        for day in {shift.day, last}:
            scheduled_weeks.add((shift.employee, day - timedelta(days=(day.weekday() - first_day) % 7)))
    out = []
    for employee, start in sorted(scheduled_weeks):
        w_start = datetime.combine(start, datetime.min.time())
        longest = _longest_free(by_employee[employee], w_start, w_start + timedelta(days=7))
        if longest < esa.WEEKLY_REST_MIN:
            out.append(
                Finding(
                    "pay",
                    "weekly-rest",
                    "s. 36(1)",
                    employee,
                    start,
                    f"week of {start}: longest time off is {hm(longest)}, not 32 h; "
                    "work in the missing rest period is paid at time and a half",
                )
            )
    return out


def _weekly_rest_rolling(shifts: list[Shift], past: list[Shift], by_employee: dict[str, list[Shift]]) -> list[Finding]:
    if not shifts:
        return []
    first = min(s.day for s in shifts)
    last = max(s.day for s in shifts)
    last_start = max(last - timedelta(days=6), first)
    past_first = min((s.day for s in past), default=first)
    out = []
    for employee in sorted({s.employee for s in shifts}):
        items = by_employee[employee]
        own_first = min(s.day for s in shifts if s.employee == employee)
        start = min(max(own_first - timedelta(days=6), past_first), first)
        starts = [start + timedelta(days=i) for i in range((last_start - start).days + 1)]
        free = []
        for day in starts:
            w_start = datetime.combine(day, datetime.min.time())
            free.append((_longest_free(items, w_start, w_start + timedelta(days=7)), day))
        short = sum(1 for minutes, _ in free if minutes < esa.WEEKLY_REST_MIN)
        longest, day = min(free)
        if short:
            out.append(
                Finding(
                    "pay",
                    "weekly-rest",
                    "s. 36(1)",
                    employee,
                    day,
                    f"7 days from {day} to {day + timedelta(days=6)}: longest time off is {hm(longest)}, not 32 h "
                    f"({short} of {len(starts)} rolling weeks short); "
                    "work in the missing rest period is paid at time and a half",
                )
            )
    return out


def minimum_daily_pay(shifts: list[Shift]) -> list[Finding]:
    """s. 34(1): an employee who reports for work is paid for at least 2 hours."""
    out = []
    for group in _groups(shifts):
        minutes = sum(s.minutes for s in group)
        if minutes < esa.MIN_DAILY_PAY_MIN:
            out.append(
                Finding(
                    "pay",
                    "minimum-daily-pay",
                    "s. 34",
                    group[0].employee,
                    group[0].day,
                    f"scheduled for {hm(minutes)}; must be paid for at least 2 h",
                )
            )
    return out


def minimum_wage(shifts: list[Shift], wages: dict[str, str]) -> list[Finding]:
    """s. 16: the hourly wage is at least the general minimum wage on the day worked."""
    out = []
    seen: set[tuple[str, Decimal]] = set()
    for shift in shifts:
        if shift.employee not in wages:
            continue
        wage = Decimal(wages[shift.employee])
        floor = esa.minimum_wage(shift.day)
        if floor is not None and wage < floor and (shift.employee, floor) not in seen:
            seen.add((shift.employee, floor))
            out.append(
                Finding(
                    "violation",
                    "minimum-wage",
                    "s. 16",
                    shift.employee,
                    shift.day,
                    f"hourly wage {wage} is below the minimum wage of {floor} in effect on {shift.day}",
                )
            )
    return out


def statutory_holidays(holidays: list[HolidayPay], wages: dict[str, str] | None = None) -> list[Finding]:
    """ss. 44-46: what each scheduled employee is owed for a statutory holiday, at work or not."""
    out = []
    for h in holidays:
        shift = f"works {hm(h.minutes)}" if h.minutes else "not scheduled"
        if h.entitled is None:
            section, message = "s. 44", f"{shift}; statutory holiday pay not settled: {h.reason}"
        elif not h.entitled:
            section, message = (
                "s. 44",
                f"{shift}; no statutory holiday pay: {h.reason} (paid vacation and sick days count)",
            )
        else:
            if h.average is None:
                average = f"an average day's pay (amount not known: {h.reason})"
            elif wages and h.employee in wages:
                average = f"an average day's pay of {h.amount(Decimal(wages[h.employee]))}"
            else:
                average = f"an average day's pay, equal to {hm(round(h.average))} at the regular wage"
            if h.minutes:
                over = h.minutes - esa.DAILY_DOUBLE_MIN
                double = f" and {hm(over)} at double time" if over > 0 else ""
                section = "s. 46"
                message = f"works {hm(min(h.minutes, esa.DAILY_DOUBLE_MIN))} at time and a half{double}, plus {average}"
            else:
                section, message = "s. 45", f"not scheduled; paid {average}"
        out.append(Finding("pay", "statutory-holiday", section, h.employee, h.day, f"{h.name}: {message}"))
    return out


def check(
    shifts: list[Shift],
    wages: dict[str, str] | None = None,
    rest_week: str = "sunday",
    history: Iterable[Shift] = (),
) -> list[Finding]:
    """Run every check and return the findings sorted by employee and day.

    ``history`` holds the shifts worked before the schedule. They count for the rest between shifts, the
    weekly rest and statutory holidays. Findings are only about the people and weeks in the schedule.
    """
    history = worked_before(shifts, history)
    findings = [
        *meal_breaks(shifts),
        *split_shifts(shifts),
        *rest_between_shifts(shifts, history),
        *weekly_rest(shifts, rest_week, history),
        *minimum_daily_pay(shifts),
        *(minimum_wage(shifts, wages) if wages else []),
        *statutory_holidays(holiday_pay(shifts, history), wages),
    ]
    return sorted(findings, key=lambda f: (f.employee, f.day, f.rule))
