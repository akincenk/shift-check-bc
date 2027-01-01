# shift-check-bc

[![CI](https://github.com/akincenk/shift-check-bc/actions/workflows/ci.yml/badge.svg)](https://github.com/akincenk/shift-check-bc/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/akincenk/shift-check-bc/badge)](https://scorecard.dev/viewer/?uri=github.com/akincenk/shift-check-bc)

Check a staff schedule against the hours of work, overtime and statutory holiday rules of the British Columbia Employment Standards Act before you post it. It reads the schedule from a CSV file. It lists every shift that breaks a rule or costs extra pay, with the section of the Act it comes from, and shows each person's weekly hours split into regular time, time and a half and double time.

This is a planning aid, not legal advice. See [What it does not cover](#what-it-does-not-cover).

## Who it is for

Store managers, shift supervisors and small business owners in BC who build schedules in a spreadsheet. Most payroll and scheduling tools only total the hours. The rules that are easy to get wrong are things like a meal break after five hours, eight hours off between a closing and an opening shift, a split shift that runs too long, or a sixth day that turns into overtime. This tool finds those before the schedule goes on the wall.

## Rules checked

| Rule | Section | Kind |
| --- | --- | --- |
| no more than 5 consecutive hours without a meal break of at least 30 minutes | s. 32 | violation |
| a split shift is completed within 12 hours of starting work | s. 33 | violation |
| at least 2 hours' pay when an employee reports for work | s. 34 | pay |
| at least 8 consecutive hours free between shifts | s. 36(2) | violation |
| 32 consecutive hours free each week, or time and a half for work in that period | s. 36(1) | pay |
| time and a half over 8 hours a day, double time over 12 | s. 40(1) | hours table |
| time and a half over 40 hours a week, counting only the first 8 hours of each day | s. 40(2), (3) | hours table |
| 1.5x up to 12 hours and 2x after for work on a statutory holiday, plus an average day's pay | ss. 44, 46 | pay |
| an average day's pay for a statutory holiday off | ss. 44, 45 | pay |
| hourly wage at least the general minimum wage on the day worked (with `--wages`) | s. 16 | violation |

`violation` means the schedule should be changed. `pay` means it is allowed but costs extra or sets a pay floor.

Sources: the [Employment Standards Act](https://www.bclaws.gov.bc.ca/civix/document/id/complete/statreg/00_96113_01) (RSBC 1996, c. 113) on BC Laws, and the BC government minimum wage announcements ($17.85 from June 1, 2025; $18.25 from June 1, 2026). All numbers are in [`src/shift_check/esa.py`](src/shift_check/esa.py) with the section they come from.

## Install

Python 3.11 or newer. No runtime dependencies.

```sh
git clone https://github.com/akincenk/shift-check-bc
cd shift-check-bc
python3 -m venv .venv && . .venv/bin/activate
pip install -e .            # add '.[dev]' to run the tests
```

## Use

```sh
shift-check check examples/schedule.csv --wages examples/wages.csv
```

```text
16 shifts, 4 violations, 2 pay notes

VIOLATION  E101          2026-11-17  s. 32     09:00-19:00: 6 h 30 min without a meal break of at least 30 min (limit 5 h)
PAY        E102          2026-11-15  s. 34     scheduled for 1 h 30 min; must be paid for at least 2 h
VIOLATION  E102          2026-11-21  s. 36(2)  only 7 h 30 min free between Fri 23:30 and Sat 07:00 (needs 8 h)
VIOLATION  E102          2026-11-21  s. 33     split shift 07:00 to 20:00 spans 13 h (limit 12 h)
VIOLATION  E103          2026-11-15  s. 16     hourly wage 18.00 is below the minimum wage of 18.25 in effect on 2026-11-15
PAY        E103          2026-11-15  s. 36(1)  week of 2026-11-15: longest time off is 22 h, not 32 h; work in the missing rest period is paid at time and a half

employee  week of     total        regular      1.5x        2x   gross pay
E101      2026-11-15  49 h 15 min  40 h         9 h 15 min  0 h  1050.56
E102      2026-11-15  17 h 30 min  16 h 30 min  1 h         0 h  328.50
E103      2026-11-15  45 h         40 h         5 h         0 h  855.00
```

`--rest-week` sets the day the week starts for the 32-hour weekly rest check (`sunday` by default, any day from `monday` to `saturday`), or `rolling` to check every 7 days in a row that start at midnight within the schedule and report the worst one per person. With `--history`, `rolling` also checks the 7-day runs that start in the history and reach the person's first scheduled shift.

The exit code is `0` when there are no violations, `1` when there are, and `2` for bad input, so it can run in a script or a CI job that checks a schedule file. `--format csv` and `--format json` give machine-readable output. `shift-check hours` prints only the weekly table.

### Shifts worked before the schedule

`--history` takes a file in the same format with the shifts already worked. Give it when the schedule starts in the middle of a week or right after a late shift:

```sh
shift-check check schedule.csv --history history.csv
```

- The first shift of each person is compared with their last one in the history (s. 36(2)).
- Days already worked count towards the 40 hours of that week (s. 40(2)) and the 32 hours of weekly rest (s. 36(1)).
- Findings and the hours and pay table are only about the schedule. The table lists the hours and pay of the scheduled days, so three 8-hour days after 32 hours in the history show as 24 hours, 16 of them at 1.5x. A weekly rest finding carries the first day of its week, which can be before the schedule.
- History rows from the first day of the schedule on are ignored, and people who are only in the history are left out.

The same file settles statutory holiday pay, see below.

### Statutory holidays

A statutory holiday in the weeks of the schedule gets one line per scheduled person, whether they work that day or not. Who is entitled, and to how much, depends on the 30 days before it, so give those shifts with `--history`:

```sh
shift-check check examples/holiday-week.csv --history examples/holiday-history.csv --wages examples/holiday-wages.csv
```

```text
PAY        S01           2027-01-01  s. 46     New Year's Day: works 8 h at time and a half, plus an average day's pay of 160.00
PAY        S02           2027-01-01  s. 45     New Year's Day: not scheduled; paid an average day's pay of 172.00
PAY        S04           2027-01-01  s. 44     New Year's Day: not scheduled; no statutory holiday pay: 8 of the 30 days before it have work or pay on file, 15 are needed (paid vacation and sick days count)
PAY        S06           2027-01-01  s. 44     New Year's Day: works 8 h; statutory holiday pay not settled: first shift on file is 2026-12-08; entitled only if employed since 2026-12-02
```

(four of the six lines). Without enough history the line says from which date shifts are needed. The hours and pay table pays holiday work under s. 46 once the entitlement is known, and like any other day until then. The average day's pay has its own `holiday pay` column and is part of the gross pay when the amount is known; `shift-check hours` ends with a list of the people whose amount is not included.

### Schedule file

```csv
employee,date,start,end,breaks
E101,2026-11-17,09:00,19:00,12:00-12:30
E103,2026-11-16,22:00,06:00,01:30-02:00
E102,2026-11-21,07:00,11:00,
E102,2026-11-21,15:00,20:00,
```

- `employee` is any ID. Use IDs, not names, if the file leaves your computer.
- Format the `date` column as `YYYY-MM-DD` before saving. Only midnight can follow the date, as in `2027-01-04 0:00:00`. The reader rejects dates like `1/4/2027` because they could mean January 4 or April 1.
- Times are local times, like `07:30`. Times saved from a spreadsheet also work: `7:30:00`, `7:30 PM` or `7:30 p.m.`, and `24:00` as an end time. Seconds other than `:00` are refused. An end time that is not after the start ends the next day.
- `breaks` lists unpaid breaks separated by `;`. Breaks of 30 minutes or more are meal breaks.
- Two rows for the same person on the same day, less than 8 hours apart, are one split shift.
- Every bad line is reported with its line number, and overlapping shifts for one person are refused.

[`examples/cafe-export.csv`](examples/cafe-export.csv) is a made-up two-week schedule for a 12-person cafe with times in the forms a spreadsheet saves them.

`--wages` takes a CSV with `employee,hourly_wage` to add gross pay and the minimum wage check.

## How it reads the Act

Some rules need a choice where the Act does not spell out the detail. The choices are:

- **Day and week.** Hours count towards the day the shift starts, following the definition of "day" for shifts over midnight. Overtime weeks start on Sunday, as the definition of "week" says for overtime. For s. 36 the Act lets the week start on any day, so the weekly rest check uses Sunday weeks unless `--rest-week` says otherwise. A shift that runs into the week from the week before counts up to the edge of the week, and time outside the schedule and history files counts as free. `--rest-week rolling` is the strictest reading: every run of 7 days must have 32 hours free.
- **Split shift.** The Act does not define it. Here, parts on the same day with less than 8 hours between them form one split shift. With 8 hours or more between them they are two shifts, and s. 36(2) is met.
- **Short breaks.** A break under 30 minutes is not a meal break, so the 5-hour count does not restart at it. The time is still taken off the hours worked, because the file says it is unpaid.
- **Statutory holidays.** The dates follow s. 1 and the province's [guideline for s. 44](https://www2.gov.bc.ca/gov/content/employment-business/employment-standards-advice/employment-standards/forms-resources/igm/esa-part-5-section-44), from 2023 on. A night shift belongs to the holiday if it starts on it. Time worked after midnight on the first of the 30 days counts. Holiday hours count towards the 40-hour week, but an hour that is both holiday work and weekly overtime is paid at time and a half once ([guideline for s. 40](https://www2.gov.bc.ca/gov/content/employment-business/employment-standards-advice/employment-standards/forms-resources/igm/esa-part-4-section-40)).
- **Average day's pay.** Pay for the 30 days before the holiday without overtime, divided by the days worked. An earlier statutory holiday in those 30 days counts as a paid day, and the time and a half for working on it counts as statutory holiday pay, except for hours that are also over 40 in the week, which are weekly overtime. All days use the wage in the `--wages` file.
- **30 days of employment.** The files hold shifts, not hiring dates. A first shift at least 30 days before the holiday settles it. Otherwise the line says since when the person must have been employed.
- **Meal breaks on call.** If staff must stay available during a meal break, s. 32(2) says it counts as time worked. Leave such breaks out of the `breaks` column.

## What it does not cover

- Occupations that are excluded from these rules or have their own rules in the Employment Standards Regulation, and anyone covered by a collective agreement with different terms.
- Averaging agreements (s. 37) and variances granted by the Director.
- Vacation pay and the emergency exception to s. 36(2).
- For statutory holidays: another day off agreed instead of the holiday (s. 48), managers, who are excluded from Part 5 (s. 36 of the Regulation), paid vacation and sick days in the 30 days, which are not in a shift file but count, and people who are not on the schedule at all. The pay floors of s. 34 and s. 36(1) are listed but are not in the gross pay or the average.
- Reporting pay when a shift is cut short on the day (s. 34(2), (3)). The tool checks the schedule, not what happened.

Check the [Employment Standards Branch](https://www2.gov.bc.ca/gov/content/employment-business/employment-standards-advice/employment-standards) for anything outside these limits. Some of them are planned in [ROADMAP.md](ROADMAP.md).

## Code layout

| File | Role |
| --- | --- |
| `src/shift_check/esa.py` | the numbers from the Act and the minimum wage table, each with its section |
| `src/shift_check/schedule.py` | `Shift`, CSV loading, night shifts, breaks, overlap check |
| `src/shift_check/hours.py` | daily and weekly overtime split (s. 40), holiday work (s. 46) and gross pay with `Decimal` |
| `src/shift_check/holidays.py` | statutory holiday dates, entitlement and an average day's pay (ss. 44 and 45) |
| `src/shift_check/checks.py` | one function per rule, each returning `Finding`s |
| `src/shift_check/cli.py` | the `shift-check` command |

A new rule is one function in `checks.py` that takes the shifts and returns findings, plus one line in `check()`.

## Development

```sh
pip install -e '.[dev]'
ruff check . && ruff format --check . && pytest -q
```

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT, see [LICENSE](LICENSE).
