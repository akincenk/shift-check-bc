from datetime import date, timedelta
from decimal import Decimal

import pytest

from shift_check import HolidayPay, check, holiday_pay, load_schedule, load_wages, make_shift, statutory_holidays, weeks
from shift_check.cli import main

NEW_YEAR = date(2027, 1, 1)


def shifts(first, last, weekdays=range(7), start="09:00", end="17:00", employee="E1", skip=()):
    """One shift per day on the given weekdays (Monday is 0), 8 h by default."""
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    return [make_shift(employee, str(d), start, end) for d in days if d.weekday() in weekdays and d not in skip]


# Dates published by the province: gov.bc.ca, "Statutory holidays in British Columbia" (read 2026-12-31).
PUBLISHED = {
    2023: "01-01 02-20 04-07 05-22 07-01 08-07 09-04 09-30 10-09 11-11 12-25",
    2024: "01-01 02-19 03-29 05-20 07-01 08-05 09-02 09-30 10-14 11-11 12-25",
    2025: "01-01 02-17 04-18 05-19 07-01 08-04 09-01 09-30 10-13 11-11 12-25",
    2026: "01-01 02-16 04-03 05-18 07-01 08-03 09-07 09-30 10-12 11-11 12-25",
    2027: "01-01 02-15 03-26 05-24 07-01 08-02 09-06 09-30 10-11 11-11 12-25",
}


@pytest.mark.parametrize("year", PUBLISHED)
def test_published_dates(year):
    assert [f"{d:%m-%d}" for d in sorted(statutory_holidays(year))] == PUBLISHED[year].split()


def test_canada_day_on_a_sunday_moves_and_old_years_are_empty():
    assert statutory_holidays(2029)[date(2029, 7, 2)] == "Canada Day"
    assert date(2029, 7, 1) not in statutory_holidays(2029)
    assert statutory_holidays(2022) == {}


def test_guideline_example_new_years_day():
    # Guideline for s. 46: $20 an hour, 8-hour shifts, Christmas Day off, 10 h on New Year's Day: $460.
    past = shifts(date(2025, 11, 23), date(2025, 12, 27), {0, 1, 2, 5, 6})
    week = [
        *shifts(date(2025, 12, 28), date(2025, 12, 31), {0, 1, 2, 6}),
        make_shift("E1", "2026-01-01", "08:00", "18:00"),
    ]
    [h] = holiday_pay(week, past)
    assert (h.entitled, h.minutes, h.amount(Decimal("20"))) == (True, 600, Decimal("160.00"))
    [w] = weeks(week, {"E1": "20"}, [h])
    assert (w.regular, w.holiday, w.daily_ot) == (32 * 60, 600, 0)
    assert w.pay == 32 * 20 + Decimal("460.00")


def entitled(day):
    return HolidayPay("E1", day, "Holiday", 480, True)


def test_guideline_example_holiday_and_weekly_overtime():
    # Guideline for s. 40: six 8-hour days, Monday to Saturday.
    week = shifts(date(2026, 11, 16), date(2026, 11, 21))
    [monday] = weeks(week, None, [entitled(date(2026, 11, 16))])
    assert (monday.holiday, monday.weekly_ot, monday.regular) == (480, 480, 32 * 60)
    [saturday] = weeks(week, None, [entitled(date(2026, 11, 21))])
    assert (saturday.holiday, saturday.weekly_ot, saturday.time_and_half) == (0, 480, 480)  # not paid twice


def test_holiday_work_over_12_hours_is_double_time():
    day = make_shift("E1", "2027-01-01", "06:00", "19:30")
    [w] = weeks([day], None, [entitled(NEW_YEAR)])
    assert (w.regular, w.holiday, w.double) == (0, 720, 90)
    past = shifts(date(2026, 11, 22), date(2026, 12, 31), skip={date(2026, 12, 25)})
    [f] = [f for f in check([day], history=past) if f.rule == "statutory-holiday"]
    assert "12 h at time and a half and 1 h 30 min at double time, plus an average day's pay" in f.message
    [f] = [f for f in check([make_shift("E1", "2027-01-01", "06:00", "18:00")], history=past) if f.section == "s. 46"]
    assert "works 12 h at time and a half, plus" in f.message


def test_night_shift_belongs_to_the_day_it_starts():
    # Guideline for s. 46: 22:00 to 07:00 with a one-hour break, around Canada Day.
    def night(day):
        return make_shift("E1", day, "22:00", "07:00", "02:00-03:00")

    nights = [date(2026, 5, 17) + timedelta(days=i) for i in range(44)]  # to June 29
    past = [night(str(d)) for d in nights if d.weekday() < 5]
    [on] = holiday_pay([night("2026-07-01")], past)
    assert (on.entitled, on.minutes, on.average) == (True, 480, 480)
    [before] = holiday_pay([night("2026-06-30")], past)
    assert (before.day, before.entitled, before.minutes) == (date(2026, 7, 1), True, 0)


# The 30 days before Family Day, 2027-02-15, are January 16 to February 14. No other holiday is in them.
FAMILY_DAY = date(2027, 2, 15)


def family_day(past):
    return holiday_pay([make_shift("E1", "2027-02-15", "09:00", "17:00")], past)[0]


def test_fifteen_of_thirty_days():
    old = make_shift("E1", "2027-01-10", "09:00", "17:00")
    fifteen = shifts(date(2027, 1, 31), date(2027, 2, 14))
    assert family_day([old, *fifteen]).entitled is True
    h = family_day([old, *fifteen[1:]])
    assert h.entitled is False and h.reason.startswith("14 of the 30 days")
    # January 16 is the first day that counts, January 15 does not.
    assert family_day([old, make_shift("E1", "2027-01-16", "09:00", "17:00"), *fifteen[1:]]).entitled is True
    assert family_day([old, make_shift("E1", "2027-01-15", "09:00", "17:00"), *fifteen[1:]]).entitled is False


def test_night_shift_into_the_first_of_the_thirty_days():
    # Guideline for s. 44: the time worked after midnight on that calendar day counts.
    old = make_shift("E1", "2027-01-10", "09:00", "17:00")
    fourteen = shifts(date(2027, 2, 1), date(2027, 2, 14), start="10:00", end="14:00")
    h = family_day([old, make_shift("E1", "2027-01-15", "22:00", "06:00"), *fourteen])
    assert h.entitled is True and h.average == (14 * 240 + 360) / 15
    assert family_day([old, make_shift("E1", "2027-01-15", "16:00", "24:00"), *fourteen]).entitled is False


def test_night_shift_on_a_holiday_31_days_before():
    # In 2027 Thanksgiving Day is October 11, the day before the 30 days of Remembrance Day start.
    office = shifts(date(2027, 6, 1), date(2027, 11, 6), {0, 1, 2, 3, 4}, skip={date(2027, 10, 11), date(2027, 10, 12)})
    week = shifts(date(2027, 11, 8), date(2027, 11, 12))
    cases = [
        ("20:00", "08:00", 480 * 1.5),
        ("20:00", "10:00", 480 * 1.5 + 120 * 2),
        ("14:00", "04:00", 120 * 1.5 + 120 * 2),
    ]
    for start, end, after_midnight in cases:
        [h] = holiday_pay(week, [*office, make_shift("E1", "2027-10-11", start, end)])
        # 21 ordinary days from October 13 to November 10, and October 12 with the hours after midnight.
        assert h.average == pytest.approx((21 * 480 + after_midnight) / 22)
    # Good Friday 2030 is 31 days before the 30 days of Victoria Day end; its first 8 h are weekly overtime.
    past = [
        *shifts(date(2030, 3, 1), date(2030, 4, 12), {0, 1, 2, 3, 4}),
        *shifts(date(2030, 4, 14), date(2030, 4, 18)),
        make_shift("E1", "2030-04-19", "22:00", "10:00"),
        *shifts(date(2030, 4, 22), date(2030, 5, 17), {0, 1, 2, 3, 4}),
    ]
    [h] = holiday_pay([make_shift("E1", "2030-05-21", "09:00", "17:00")], past)
    assert h.day == date(2030, 5, 20) and h.average == pytest.approx((20 * 480 + 240 * 1.5) / 21)


def test_unsettled_holiday_31_days_before_does_not_matter():
    office = shifts(date(2027, 6, 1), date(2027, 11, 5), {0, 1, 2, 3, 4}, employee="E2")
    hired = shifts(date(2027, 9, 20), date(2027, 11, 5), {0, 1, 2, 3, 4}, skip={date(2027, 10, 11)})
    [h] = holiday_pay(shifts(date(2027, 11, 8), date(2027, 11, 12)), [*office, *hired])
    assert (h.entitled, h.average) == (True, 480)
    # It does when they worked that day past midnight, because the rate of those hours is not known.
    night = make_shift("E1", "2027-10-11", "20:00", "08:00")
    [h] = holiday_pay(shifts(date(2027, 11, 8), date(2027, 11, 12)), [*office, *hired, night])
    assert (h.entitled, h.average) == (True, None) and "depends on Thanksgiving Day" in h.reason


def test_overtime_is_left_out_of_the_average():
    old = shifts(date(2027, 1, 10), date(2027, 1, 30), {0, 1, 2, 3, 4})
    long_days = shifts(date(2027, 1, 31), date(2027, 2, 14), {0, 1, 2, 3, 4}, end="20:00")
    assert family_day([*old, *long_days]).average == 480
    seven_days = shifts(date(2027, 1, 10), date(2027, 2, 14))  # hours over 40 on Friday and Saturday
    weekly = family_day(seven_days)
    # Jan 16 is a Saturday (0 h), then four full weeks of 40 h and Sunday Feb 14.
    assert weekly.average == (4 * 2400 + 480) * 1 / 30


def test_employed_for_thirty_days():
    others = shifts(date(2027, 1, 10), date(2027, 2, 14), employee="E2")
    in_time = shifts(date(2027, 1, 16), date(2027, 2, 14))
    assert family_day([*others, *in_time]).entitled is True
    late = family_day([*others, *in_time[1:]])
    assert late.entitled is None and "only if employed since 2027-01-16" in late.reason


def test_worked_holiday_counts_in_the_next_average():
    # Christmas Day worked: 8 h at 1.5 plus 8 h average day's pay is 20 h of regular pay on one day.
    past = shifts(date(2026, 11, 22), date(2026, 12, 26), {1, 2, 3, 4, 5})
    week = shifts(date(2026, 12, 29), date(2027, 1, 2), {1, 2, 3, 5})
    [h] = holiday_pay(week, past)
    days = 22  # December 2 to 31, Tuesday to Saturday
    assert h.average == pytest.approx((21 * 480 + 1200) / days)
    # 13 h on Christmas Day: 12 h at 1.5, 1 h at 2, and the average day's pay of 8 h. None of it is overtime.
    long_day = make_shift("E1", "2026-12-25", "06:00", "19:00")
    [h] = holiday_pay(week, [*(s for s in past if s.day != long_day.day), long_day])
    assert h.average == pytest.approx((21 * 480 + 1080 + 120 + 480) / days)


def test_holiday_with_everyone_off_is_reported_once():
    past = shifts(date(2026, 11, 22), date(2026, 12, 26), {0, 1, 2, 3, 4}, skip={date(2026, 12, 25)})
    closed = shifts(date(2026, 12, 28), date(2026, 12, 31))
    assert [h.day for h in holiday_pay(closed, past)] == [NEW_YEAR]
    # A Monday to Sunday schedule does not reach into the next week.
    monday_to_sunday = shifts(date(2026, 12, 21), date(2026, 12, 27))
    assert [h.day for h in holiday_pay(monday_to_sunday)] == [date(2026, 12, 25)]
    # Closed on Victoria Day: the schedule starts on Tuesday.
    tuesday = shifts(date(2027, 5, 25), date(2027, 5, 28))
    assert [h.day for h in holiday_pay(tuesday, shifts(date(2027, 4, 1), date(2027, 5, 22)))] == [date(2027, 5, 24)]
    # The previous schedule already had the holiday.
    assert holiday_pay(tuesday, shifts(date(2027, 4, 1), date(2027, 5, 24))) == []


def test_missing_history_is_not_a_no():
    [h] = holiday_pay(shifts(date(2026, 12, 27), date(2027, 1, 2)))
    assert h.entitled is None and "from 2026-11-22 on with --history" in h.reason
    # 20 days are enough to be entitled, but not for the amount.
    [h] = holiday_pay(shifts(date(2026, 12, 27), date(2027, 1, 2)), shifts(date(2026, 12, 1), date(2026, 12, 20)))
    assert h.entitled is True and h.average is None
    # The same with no other holiday in the 30 days: the week of January 10 is not on file.
    h = family_day(shifts(date(2027, 1, 14), date(2027, 2, 14)))
    assert h.entitled is True and h.average is None and "from 2027-01-10 on" in h.reason
    # Christmas Day may or may not be a paid day for someone who started on December 1.
    others = shifts(date(2026, 11, 22), date(2026, 12, 26), employee="E2")
    hired = [*others, *shifts(date(2026, 12, 1), date(2026, 12, 26), skip={date(2026, 12, 25)})]
    [h] = holiday_pay(shifts(date(2026, 12, 27), date(2027, 1, 2)), hired)
    assert (
        h.entitled is True
        and h.average is None
        and "depends on Christmas Day: first shift on file is 2026-12-01" in h.reason
    )
    # A forgotten file between the history and the schedule.
    old = shifts(date(2026, 11, 22), date(2026, 12, 10), {0, 1})
    [h] = holiday_pay(shifts(date(2026, 12, 27), date(2027, 1, 2)), old)
    assert h.entitled is None and "no shifts on file between 2026-12-08 and 2026-12-27" in h.reason


def test_history_from_the_asked_day_gives_the_same_amount():
    # The 30 days before Canada Day 2025, a Tuesday, start on Sunday June 1, with a night shift running into it.
    past = [
        *shifts(date(2025, 4, 1), date(2025, 5, 29), {0, 1, 2, 3}),
        make_shift("E1", "2025-05-31", "22:00", "06:00"),
        *shifts(date(2025, 6, 1), date(2025, 6, 29), {6, 0, 1, 2, 3}),
    ]
    week = shifts(date(2025, 6, 30), date(2025, 7, 3))
    [h] = holiday_pay(week, past)
    assert h.amount(Decimal("20")) == Decimal("165.45")
    assert holiday_pay(week, [s for s in past if s.day >= date(2025, 5, 25)]) == [h]
    [late] = holiday_pay(week, [s for s in past if s.day >= date(2025, 6, 1)])
    assert late.average is None and "from 2025-05-25 on" in late.reason


def test_history_that_overlaps_the_schedule_is_not_counted_twice():
    past = shifts(date(2026, 11, 22), date(2026, 12, 26), {0, 1, 2, 3, 4})
    week = shifts(date(2026, 12, 27), date(2027, 1, 2), {0, 1, 2, 3, 4})
    assert holiday_pay(week, [*past, *week]) == holiday_pay(week, past)


def test_example_files(examples, capsys):
    week = load_schedule(examples / "holiday-week.csv")
    past = load_schedule(examples / "holiday-history.csv")
    wages = load_wages(examples / "holiday-wages.csv")
    by_employee = {h.employee: h for h in holiday_pay(week, past)}
    assert {e: h.entitled for e, h in by_employee.items()} == {
        "S01": True, "S02": True, "S03": True, "S04": False, "S05": True, "S06": None,
    }  # fmt: skip
    pay = {w.employee: w.pay for w in weeks(week, wages, by_employee.values())}
    # S01: 32 h x 20 + 8 h x 30 + 160. S02 is off: 32 h x 21.50 + 172.
    assert pay["S01"] == Decimal("1040.00") and pay["S02"] == Decimal("860.00")
    # S04 is not entitled and S06 is not settled, so both get their normal pay.
    assert pay["S04"] == Decimal("182.50") and pay["S06"] == Decimal("740.00")
    args = [str(examples / "holiday-week.csv"), "--history", str(examples / "holiday-history.csv")]
    assert main(["check", *args, "--wages", str(examples / "holiday-wages.csv")]) == 0
    out = capsys.readouterr().out
    assert "plus an average day's pay of 160.00" in out and "holiday pay" in out
    assert main(["check", *args, "--format", "json", "--wages", str(examples / "holiday-wages.csv")]) == 0
    assert '"holiday_pay": "160.00"' in capsys.readouterr().out
    assert main(["hours", *args]) == 0
    assert "not included (see shift-check check): S06 2027-01-01\n" in capsys.readouterr().out


def test_bad_history_names_the_file(examples, write, capsys):
    bad = write("h.csv", "employee,date,start,end\nE1,x,09:00,10:00\n")
    assert main(["check", str(examples / "schedule.csv"), "--history", str(bad)]) == 2
    assert "history file: line 2" in capsys.readouterr().err
