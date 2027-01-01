"""Rest and weekly overtime look back at the shifts worked before the schedule (ss. 36 and 40)."""

from datetime import date, timedelta
from decimal import Decimal

from shift_check import check, make_shift, weeks
from shift_check.cli import main

SUNDAY = date(2026, 11, 15)


def days(first, last, employee="E1", start="09:00", end="17:00"):
    """One 8-hour shift a day from ``SUNDAY + first`` to ``SUNDAY + last``, without a meal break."""
    return [make_shift(employee, str(SUNDAY + timedelta(days=i)), start, end) for i in range(first, last + 1)]


def found(rule, shifts, history=(), rest_week="sunday"):
    return [f for f in check(shifts, rest_week=rest_week, history=history) if f.rule == rule]


def test_issue_33_example(write, capsys):
    head = "employee,date,start,end,breaks\n"
    past = write("history.csv", head + "E1,2026-11-21,15:00,23:00,18:00-18:30\n")
    new = write("schedule.csv", head + "E1,2026-11-22,05:00,12:00,09:00-09:30\n")
    assert main(["check", str(new)]) == 0
    capsys.readouterr()
    assert main(["check", str(new), "--history", str(past)]) == 1
    out = capsys.readouterr().out
    assert "1 shifts, 1 violations, 0 pay notes" in out
    assert "2026-11-22  s. 36(2)  only 6 h free between Sat 23:00 and Sun 05:00 (needs 8 h)" in out


def test_rest_after_a_night_shift_in_the_history():
    past = [make_shift("E1", "2026-11-21", "22:00", "06:00")]
    [f] = found("rest-between-shifts", [make_shift("E1", "2026-11-22", "13:00", "17:00")], past)
    assert f.day == date(2026, 11, 22) and "only 7 h free between Sun 06:00 and Sun 13:00" in f.message
    assert found("rest-between-shifts", [make_shift("E1", "2026-11-22", "14:00", "18:00")], past) == []
    # Still at work when the schedule starts.
    [f] = found("rest-between-shifts", [make_shift("E1", "2026-11-22", "05:00", "09:00")], past)
    assert "starts Sun 05:00, before the previous shift ends Sun 06:00" in f.message


def test_problems_inside_the_history_are_not_reported():
    past = [*days(0, 6), make_shift("E1", "2026-11-21", "20:00", "23:30"), *days(0, 6, "E2")]
    new = days(8, 8)  # Monday of the next week
    for rest_week in ("sunday", "rolling", "wednesday"):
        assert {f.rule for f in check(new, rest_week=rest_week, history=past)} == {"meal-break"}


def test_weekly_overtime_counts_the_days_already_worked():
    past, new = days(0, 3), days(4, 6)  # Sunday to Wednesday, then Thursday to Saturday
    [w] = weeks(new, {"E1": "20"}, history=past)
    # 32 h before the schedule: Thursday reaches 40, Friday and Saturday are over. Only the 24 new hours are listed.
    assert (w.start, w.minutes, w.regular, w.weekly_ot) == (SUNDAY, 24 * 60, 8 * 60, 16 * 60)
    assert w.pay == Decimal("640.00")  # 8 x 20 + 16 x 30
    # s. 40(3): a 12-hour day in the history counts as 8.
    [w] = weeks(new, history=days(0, 3, start="06:00", end="18:00"))
    assert (w.regular, w.weekly_ot, w.daily_ot) == (8 * 60, 16 * 60, 0)
    # The week before does not count.
    [w] = weeks(new, history=days(-7, -1))
    assert w.weekly_ot == 0


def test_weekly_overtime_in_both_commands(write, capsys):
    def rows(first, last):
        lines = [f"E1,{SUNDAY + timedelta(days=i)},09:00,17:30,13:00-13:30\n" for i in range(first, last + 1)]
        return "employee,date,start,end,breaks\n" + "".join(lines)

    args = [str(write("s.csv", rows(4, 6))), "--history", str(write("h.csv", rows(0, 3)))]
    for command in ("check", "hours"):
        assert main([command, *args]) == 0
        [line] = [x for x in capsys.readouterr().out.splitlines() if x.startswith("E1 ")]
        assert line.split() == ["E1", "2026-11-15", "24", "h", "8", "h", "16", "h", "0", "h"]


def test_weekly_rest_counts_the_days_already_worked():
    past, new = days(0, 3), days(4, 6)
    assert found("weekly-rest", new) == []
    [f] = found("weekly-rest", new, past)
    assert f.day == SUNDAY and "longest time off is 16 h" in f.message


def test_weekly_rest_week_start_with_history():
    past, new = days(3, 6), days(7, 9)  # Wednesday to Saturday, then Sunday to Tuesday
    assert found("weekly-rest", new, past) == []  # each Sunday week has 32 h free
    [f] = found("weekly-rest", new, past, "wednesday")
    assert f.day == SUNDAY + timedelta(days=3)


def test_rolling_weekly_rest_reaches_into_the_history():
    past, new = days(3, 6), days(7, 9)
    assert found("weekly-rest", new, rest_week="rolling") == []
    [f] = found("weekly-rest", new, past, "rolling")
    assert f.day == SUNDAY + timedelta(days=3) and "longest time off is 16 h" in f.message
    # The history starts on Wednesday, so 4 windows start in it and 1 in the schedule. From Wednesday on there are
    # 16 h free, from Thursday on 31 h (Tuesday 17:00 to the end of Wednesday).
    assert "(2 of 5 rolling weeks short)" in f.message
    # Seven days in a row in the history, then a first shift on Wednesday: windows with the new shift have time off.
    late = [*days(10, 10), *days(7, 9, "E2")]
    assert [f.employee for f in found("weekly-rest", late, days(0, 6), "rolling")] == []


def test_history_rows_from_the_first_day_of_the_schedule_on_are_ignored():
    past, new = days(0, 3), days(4, 6)
    repeated = [*past, *days(4, 6), make_shift("E1", "2026-11-19", "01:00", "05:00")]
    assert check(new, history=repeated) == check(new, history=past)
    assert weeks(new, history=repeated) == weeks(new, history=past)


def test_person_only_in_the_history_and_empty_history():
    new = days(4, 6)
    for past in ([], days(0, 3, "E9")):
        for rest_week in ("sunday", "rolling"):
            assert check(new, rest_week=rest_week, history=past) == check(new, rest_week=rest_week)
        assert weeks(new, history=past) == weeks(new)
    assert check([], history=days(0, 3)) == [] and weeks([], history=days(0, 3)) == []
