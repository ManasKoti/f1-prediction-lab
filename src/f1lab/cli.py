"""Command-line entry point: `f1lab <command>`.

f1lab info                         version and config summary
f1lab ingest --season 2018-2026    fetch raw data into the cache
f1lab build-db                     raw cache -> processed tables -> SQLite, with validation
f1lab validate                     re-run validation on the processed tables
"""

from __future__ import annotations

import argparse
import sys

from f1lab import __version__
from f1lab.config import ConfigError, load_seasons
from f1lab.paths import data_paths


def parse_range(text: str) -> list[int]:
    """'2018-2020,2023' -> [2018, 2019, 2020, 2023]"""
    values: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if "-" in part:
            first, last = (int(x) for x in part.split("-", 1))
            values.extend(range(first, last + 1))
        elif part:
            values.append(int(part))
    return sorted(set(values))


def cmd_info(args: argparse.Namespace) -> int:
    print(f"f1lab {__version__}")
    try:
        seasons = load_seasons()
    except ConfigError as exc:
        print(f"config: {exc}", file=sys.stderr)
        return 1

    years = sorted(seasons)
    print(f"seasons configured: {years[0]}-{years[-1]} ({len(years)})")

    eras: dict[str, list[int]] = {}
    for year in years:
        eras.setdefault(seasons[year].era, []).append(year)
    for era, members in eras.items():
        print(f"  {era}: {members[0]}-{members[-1]}")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    from f1lab.ingest import fastf1_client, jolpica
    from f1lab.ingest.http import RateLimitedClient

    paths = data_paths(args.data_dir)
    cache = paths.cache / "fastf1"
    client = RateLimitedClient()
    timing_rounds = parse_range(args.timing_rounds) if args.timing_rounds else None
    timing = args.timing
    timing_failed = False
    failed_sessions: list[str] = []

    for season in parse_range(args.season):
        written = jolpica.fetch_season(season, paths.jolpica, client, refresh=args.refresh)
        print(f"{season}: jolpica {len(written)} files written ({client.requests_made} requests)")
        fastf1_client.fetch_schedule(season, paths.fastf1, cache, args.refresh)
        if not timing:
            continue

        for code, resource, key in (("R", "results", "Results"), ("S", "sprint", "SprintResults")):
            record = jolpica.load_raw(paths.jolpica, season, resource)
            rounds = [int(r["round"]) for r in jolpica.merge_races(record, key)] if record else []
            if timing_rounds is not None:
                rounds = [r for r in rounds if r in timing_rounds]
            try:
                for rnd in rounds:
                    try:
                        fastf1_client.fetch_race_session(
                            season, rnd, code, paths.fastf1, cache, args.refresh
                        )
                    except fastf1_client.SignInFailed:
                        raise
                    except fastf1_client.TimingUnavailable as exc:
                        failed_sessions.append(f"{season} R{rnd} {code}: {exc}")
                    except Exception as exc:  # one bad session shouldn't stop a backfill
                        failed_sessions.append(f"{season} R{rnd} {code}: {exc!r}")
            except fastf1_client.SignInFailed as exc:
                print(f"timing archive unavailable, skipping the rest: {exc}", file=sys.stderr)
                print(
                    "  sign in by setting F1_USERNAME and F1_PASSWORD, or run from a terminal",
                    file=sys.stderr,
                )
                timing, timing_failed = False, True
                break
            print(f"{season}: timing archive, {len(rounds)} {resource} sessions")

    if failed_sessions:
        print(f"{len(failed_sessions)} timing sessions failed:", file=sys.stderr)
        for line in failed_sessions:
            print(f"  {line}", file=sys.stderr)
    return 1 if timing_failed or failed_sessions else 0


def _report(issues) -> None:
    from f1lab.validate.checks import ERROR

    errors = [i for i in issues if i.severity == ERROR]
    warnings = [i for i in issues if i.severity != ERROR]
    for issue in errors + warnings:
        where = f"{issue.season} R{issue.round}" if issue.round else str(issue.season or "")
        print(f"  {issue.severity:<7} {issue.check:<34} {where:<10} {issue.detail}")
    print(f"validation: {len(errors)} errors, {len(warnings)} warnings")


def _validate_and_save(paths, processed) -> bool:
    from f1lab.validate.checks import has_errors, issues_frame, run_checks

    issues = run_checks(processed)
    paths.processed.mkdir(parents=True, exist_ok=True)
    issues_frame(issues).to_parquet(paths.processed / "data_issues.parquet", index=False)
    _report(issues)
    return not has_errors(issues)


def cmd_build_db(args: argparse.Namespace) -> int:
    from f1lab.store.build import build_db, build_processed

    paths = data_paths(args.data_dir)
    seasons = parse_range(args.season) if args.season else None
    processed = build_processed(paths, seasons)
    for name, df in processed.items():
        print(f"  {name:<20} {len(df):>7} rows")
    ok = _validate_and_save(paths, processed)
    if not ok and not args.allow_errors:
        print("database not built: fix the errors above or pass --allow-errors", file=sys.stderr)
        return 1
    print(f"database written to {build_db(paths, processed)}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    from f1lab.store.build import load_processed

    paths = data_paths(args.data_dir)
    return 0 if _validate_and_save(paths, load_processed(paths)) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="f1lab",
        description="F1 Prediction Lab: locked pre-race forecasts, scored after every race.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    info = sub.add_parser("info", help="show version and config summary")
    info.set_defaults(func=cmd_info)

    data_dir = argparse.ArgumentParser(add_help=False)
    data_dir.add_argument("--data-dir", help="data directory (default: ./data or $F1LAB_DATA_DIR)")

    ingest = sub.add_parser("ingest", parents=[data_dir], help="fetch raw data into the cache")
    ingest.add_argument("--season", required=True, help="season or range, e.g. 2026 or 2018-2026")
    ingest.add_argument("--refresh", action="store_true", help="re-download files already cached")
    ingest.add_argument(
        "--timing",
        action="store_true",
        help="also fetch race and sprint sessions from the timing archive (needs F1 TV)",
    )
    ingest.add_argument(
        "--timing-rounds", help="limit timing-archive race sessions to these rounds, e.g. 1-3"
    )
    ingest.set_defaults(func=cmd_ingest)

    build = sub.add_parser("build-db", parents=[data_dir], help="build tables and the database")
    build.add_argument("--season", help="only these seasons (default: everything in the cache)")
    build.add_argument(
        "--allow-errors", action="store_true", help="build the database even if validation fails"
    )
    build.set_defaults(func=cmd_build_db)

    validate = sub.add_parser("validate", parents=[data_dir], help="validate processed tables")
    validate.set_defaults(func=cmd_validate)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
