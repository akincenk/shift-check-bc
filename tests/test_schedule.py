from datetime import datetime

import pytest

from shift_check import ScheduleError, load_schedule, load_wages, make_shift


def test_day_shift_with_breaks():
    s = make_shift("E1", "2026-11-16", "09:00", "17:30", "12:00-12:30; 15:00-15:15")
    assert s.minutes == 8 * 60 + 30 - 45
    assert len(s.work()) == 3


def test_night_shift_ends_next_day_and_belongs_to_start_day():
    s = make_shift("E1", "2026-11-16", "22:00", "06:00", "01:30-02:00")
    assert s.end == datetime(2026, 11, 17, 6, 0)
    assert s.breaks[0][0] == datetime(2026, 11, 17, 1, 30)
    assert s.day.isoformat() == "2026-11-16" and s.minutes == 450


@pytest.mark.parametrize(
    "args,message",
    [
        (("2026-13-01", "09:00", "10:00"), "not YYYY-MM-DD"),
        (("2027-02-29 0:00", "09:00", "10:00"), "not YYYY-MM-DD"),
        (("2027-01-04 06:30", "09:00", "10:00"), "not YYYY-MM-DD"),
        (("2027-01-04 00:00:01", "09:00", "10:00"), "not YYYY-MM-DD"),
        (("2027-01-04 24:00", "09:00", "10:00"), "not YYYY-MM-DD"),
        (("2026-11-16", "9am", "10:00"), "use a time like 07:30"),
        (("2026-11-16", "24:00", "10:00"), "can only end a shift"),
        (("2026-11-16", "25:00", "10:00"), "out of range"),
        (("2026-11-16", "09:00", "24:30"), "out of range"),
        (("2026-11-16", "7:00:30", "10:00"), "has seconds"),
        (("2026-11-16", "13:00 PM", "17:00"), "must be 1 to 12"),
        (("2026-11-16", "0:30 AM", "17:00"), "must be 1 to 12"),
        (("2026-11-16", "09:00", "17:00", "24:00-00:30"), "can only end"),
        (("2026-11-16", "09:00", "09:00"), "same time"),
        (("2026-11-16", "09:00", "17:00", "08:00-08:30"), "not inside"),
        (("2026-11-16", "09:00", "17:00", "12:00-12:30;12:15-12:45"), "overlaps"),
        (("2026-11-16", "09:00", "17:00", "12:00"), "HH:MM-HH:MM"),
    ],
)
def test_make_shift_errors(args, message):
    with pytest.raises(ValueError, match=message):
        make_shift("E1", *args)


@pytest.mark.parametrize("midnight", ["0:00", "00:00", "0:00:00", "00:00:00"])
def test_spreadsheet_date_with_midnight(midnight):
    s = make_shift("C02", f"2027-01-04 {midnight}", "6:30 AM", "3:00 PM")
    assert s.start == datetime(2027, 1, 4, 6, 30)
    assert s.end == datetime(2027, 1, 4, 15, 0)


def test_load_reports_only_the_ambiguous_date(write):
    path = write(
        "s.csv",
        "employee,date,start,end,breaks\nC01,1/4/2027,6:00:00,14:30:00,\nC02,2027-01-04 0:00:00,6:30 AM,3:00 PM,\n",
    )
    with pytest.raises(ScheduleError) as info:
        load_schedule(path)
    assert len(info.value.errors) == 1
    error = info.value.errors[0]
    assert "line 2: date '1/4/2027'" in error
    assert "ambiguous" in error and "format the column as YYYY-MM-DD before saving" in error


@pytest.mark.parametrize(
    "start,end,breaks,expected",
    [
        ("7:00:00", "15:30:00", "11:00:00-11:30:00", ("07:00", "15:30", 480)),
        ("9:00 AM", "5:30 PM", "1:00 PM-1:30 PM", ("09:00", "17:30", 480)),
        ("6:30 a.m.", "3:00 p.m.", "", ("06:30", "15:00", 510)),
        ("12:00 PM", "8:30 PM", "", ("12:00", "20:30", 510)),
        ("10:00 PM", "6:00 AM", "", ("22:00", "06:00", 480)),
        ("9:00:00 AM", "1:00:00 PM", "", ("09:00", "13:00", 240)),
    ],
)
def test_spreadsheet_time_formats(start, end, breaks, expected):
    s = make_shift("E1", "2026-11-16", start, end, breaks)
    assert (s.start.strftime("%H:%M"), s.end.strftime("%H:%M"), s.minutes) == expected


def test_24_00_ends_the_day():
    s = make_shift("E1", "2026-11-16", "16:00", "24:00", "20:00-20:30")
    assert s.end == datetime(2026, 11, 17, 0, 0) and s.minutes == 450 and s.day.isoformat() == "2026-11-16"
    assert make_shift("E1", "2026-11-16", "16:00", "24:00:00").end == datetime(2026, 11, 17, 0, 0)
    assert make_shift("E1", "2026-11-16", "16:00", "12:00 AM").end == datetime(2026, 11, 17, 0, 0)
    night = make_shift("E1", "2026-11-16", "20:00", "02:00", "23:30-24:00")
    assert night.breaks == ((datetime(2026, 11, 16, 23, 30), datetime(2026, 11, 17, 0, 0)),)
    whole_day = make_shift("E1", "2026-11-16", "00:00", "24:00")
    assert whole_day.minutes == 24 * 60


def test_load_example(examples):
    shifts = load_schedule(examples / "schedule.csv")
    assert len(shifts) == 16 and shifts[0].employee == "E101"


def test_load_spreadsheet_export_example(examples):
    shifts = load_schedule(examples / "cafe-export.csv")
    assert len(shifts) == 102
    closer = next(s for s in shifts if s.employee == "C04")
    assert closer.end == datetime(2027, 1, 4, 0, 0) and closer.minutes == 450


def test_load_reports_every_line_and_overlaps(write):
    path = write(
        "s.csv",
        "employee,date,start,end\n,2026-11-16,09:00,10:00\nE1,2026-11-16,x,10:00\n"
        "E1,2026-11-16,09:00,17:00\nE1,2026-11-16,16:00,18:00\n",
    )
    with pytest.raises(ScheduleError) as info:
        load_schedule(path)
    assert [e.split(":")[0] for e in info.value.errors] == ["line 2", "line 3", "line 5"]
    assert "overlaps the shift on line 4" in info.value.errors[-1]


def test_missing_columns_and_empty(write):
    with pytest.raises(ScheduleError, match="missing column"):
        load_schedule(write("s.csv", "employee,date,start\nE1,2026-11-16,09:00\n"))
    with pytest.raises(ScheduleError, match="empty"):
        load_schedule(write("s.csv", ""))
    with pytest.raises(ScheduleError, match="no shifts"):
        load_schedule(write("s.csv", "employee,date,start,end\n"))


def test_wages(examples, write):
    assert load_wages(examples / "wages.csv")["E103"] == "18.00"
    with pytest.raises(ScheduleError) as info:
        load_wages(write("w.csv", "employee,hourly_wage\nE1,19.5.0\nE2,20\nE2,21\n"))
    assert len(info.value.errors) == 2
    with pytest.raises(ScheduleError, match="needs columns"):
        load_wages(write("w.csv", "employee,wage\nE1,20\n"))


def test_blank_rows_are_skipped(write):
    path = write(
        "s.csv",
        "employee,date,start,end,breaks\n,,,,\nE1,2026-11-16,09:00,10:00,\n , , ,,\n,,,,\n",
    )
    shifts = load_schedule(path)
    assert [s.line for s in shifts] == [3]
    wages = load_wages(write("w.csv", "employee,hourly_wage\nE1,19.00\n,\n"))
    assert wages == {"E1": "19.00"}


def test_row_with_text_only_past_the_header_is_not_blank(write):
    path = write("s.csv", "employee,date,start,end\nE1,2026-11-16,09:00,10:00\n,,,,oops\n")
    with pytest.raises(ScheduleError, match="line 3: empty employee"):
        load_schedule(path)
