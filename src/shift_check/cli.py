"""Command line: shift-check check | hours."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict

from .checks import WEEK_DAYS, check
from .holidays import holiday_pay
from .hours import hm, weeks
from .schedule import ScheduleError, Shift, load_schedule, load_wages

NOTICE = "Planning aid only, not legal advice. Exclusions, variances and averaging agreements are not covered."


def _load_history(path: str | None) -> list[Shift]:
    if not path:
        return []
    try:
        return load_schedule(path)
    except ScheduleError as exc:
        raise ScheduleError([f"history file: {e}" for e in exc.errors]) from None


def _week_rows(week_list) -> list[list[str]]:
    with_holidays = any(w.holiday_pay is not None for w in week_list)
    rows = [["employee", "week of", "total", "regular", "1.5x", "2x", "holiday pay", "gross pay"]]
    for w in week_list:
        money = ["" if x is None else f"{x}" for x in (w.holiday_pay, w.pay)]
        rows.append([w.employee, str(w.start), hm(w.minutes), hm(w.regular), hm(w.time_and_half), hm(w.double), *money])
    return rows if with_holidays else [r[:-2] + r[-1:] for r in rows]


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(r[c]) for r in rows) for c in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip() for r in rows)


def cmd_check(args: argparse.Namespace) -> int:
    shifts = load_schedule(args.schedule)
    wages = load_wages(args.wages) if args.wages else None
    history = _load_history(args.history)
    findings = check(shifts, wages, args.rest_week, history)
    week_list = weeks(shifts, wages, holiday_pay(shifts, history), history)
    violations = sum(1 for f in findings if f.kind == "violation")
    if args.format == "json":
        data = {
            "findings": [asdict(f) | {"day": str(f.day)} for f in findings],
            "weeks": [
                asdict(w)
                | {"start": str(w.start)}
                | {k: None if v is None else str(v) for k, v in (("pay", w.pay), ("holiday_pay", w.holiday_pay))}
                for w in week_list
            ],
        }
        sys.stdout.write(json.dumps(data, indent=2) + "\n")
    elif args.format == "csv":
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(["kind", "rule", "section", "employee", "day", "message"])
        writer.writerows([f.kind, f.rule, f.section, f.employee, f.day, f.message] for f in findings)
    else:
        print(f"{len(shifts)} shifts, {violations} violations, {len(findings) - violations} pay notes\n")
        for f in findings:
            print(f"{f.kind.upper():<9}  {f.employee:<12}  {f.day}  {f.section:<8}  {f.message}")
        print("\n" + _table(_week_rows(week_list)))
        print(f"\n{NOTICE}")
    return 1 if violations else 0


def cmd_hours(args: argparse.Namespace) -> int:
    shifts = load_schedule(args.schedule)
    wages = load_wages(args.wages) if args.wages else None
    history = _load_history(args.history)
    holidays = holiday_pay(shifts, history)
    print(_table(_week_rows(weeks(shifts, wages, holidays, history))))
    open_ones = [f"{h.employee} {h.day}" for h in holidays if h.entitled is not False and h.average is None]
    if open_ones:
        print(f"\nStatutory holiday pay not included (see shift-check check): {', '.join(open_ones)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shift-check",
        description="Check a staff schedule against the hours of work, overtime and statutory holiday rules "
        "of the BC Employment Standards Act.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func, text in (
        ("check", cmd_check, "list rule problems and weekly hours"),
        ("hours", cmd_hours, "weekly hours with the overtime split"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("schedule", help="CSV with employee, date, start, end, optional breaks")
        p.add_argument("--wages", help="CSV with employee, hourly_wage (enables pay and minimum wage checks)")
        p.add_argument(
            "--history",
            help="CSV like the schedule with the shifts worked before it, "
            "for rest, weekly overtime and statutory holiday pay",
        )
        if name == "check":
            p.add_argument("--format", choices=["text", "csv", "json"], default="text")
            p.add_argument(
                "--rest-week",
                choices=[*WEEK_DAYS, "rolling"],
                default="sunday",
                help="day the week starts for the 32-hour weekly rest check, or 'rolling' for every 7 days",
            )
        p.set_defaults(func=func)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ScheduleError, OSError) as exc:
        print(f"shift-check: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
