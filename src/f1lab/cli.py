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


RATE_LIMIT_WAIT_S = 61 * 60


def _timing_sessions(jolpica, paths, season: int, rounds_filter: list[int] | None):
    """(round, session code) for every race and sprint with Jolpica results."""
    sessions = []
    for code, resource, key in (("R", "results", "Results"), ("S", "sprint", "SprintResults")):
        record = jolpica.load_raw(paths.jolpica, season, resource)
        rounds = [int(r["round"]) for r in jolpica.merge_races(record, key)] if record else []
        sessions += [(rnd, code) for rnd in rounds if rounds_filter is None or rnd in rounds_filter]
    return sorted(sessions, key=lambda s: (s[0], s[1] == "R"))


def cmd_ingest(args: argparse.Namespace) -> int:
    import time

    from f1lab.ingest import fastf1_client, jolpica
    from f1lab.ingest.http import RateLimitedClient

    paths = data_paths(args.data_dir)
    cache = paths.cache / "fastf1"
    client = RateLimitedClient()
    timing_rounds = parse_range(args.timing_rounds) if args.timing_rounds else None
    use_fastf1 = True
    timing = args.timing
    failures: list[str] = []

    def call_fastf1(fn, *fn_args):
        """Run a FastF1 fetch, waiting out the hourly limit if --wait was given."""
        while True:
            try:
                return fn(*fn_args)
            except fastf1_client.RateLimited:
                if not args.wait:
                    raise
                print("FastF1 hourly limit reached; waiting an hour before carrying on", flush=True)
                time.sleep(RATE_LIMIT_WAIT_S)

    for season in parse_range(args.season):
        written = jolpica.fetch_season(season, paths.jolpica, client, refresh=args.refresh)
        print(f"{season}: jolpica {len(written)} files written ({client.requests_made} requests)")
        if not use_fastf1:
            continue

        try:
            call_fastf1(fastf1_client.fetch_schedule, season, paths.fastf1, cache, args.refresh)
            if not timing:
                continue
            sessions = _timing_sessions(jolpica, paths, season, timing_rounds)
            for rnd, code in sessions:
                try:
                    call_fastf1(
                        fastf1_client.fetch_race_session,
                        season,
                        rnd,
                        code,
                        paths.fastf1,
                        cache,
                        args.refresh,
                    )
                except (fastf1_client.SignInFailed, fastf1_client.RateLimited):
                    raise
                except fastf1_client.TimingUnavailable as exc:
                    failures.append(f"{season} R{rnd} {code}: {exc}")
                except Exception as exc:  # one bad session shouldn't stop a backfill
                    failures.append(f"{season} R{rnd} {code}: {exc!r}")
            print(f"{season}: timing archive, {len(sessions)} race and sprint sessions")
        except fastf1_client.SignInFailed as exc:
            print(f"timing archive stopped: {exc}", file=sys.stderr)
            print("  set F1_USERNAME and F1_PASSWORD, or run from a terminal", file=sys.stderr)
            failures.append(f"{season}: {exc}")
            timing = False
        except fastf1_client.RateLimited as exc:
            print(f"timing archive stopped at {season}: {exc}", file=sys.stderr)
            print(
                "  everything fetched so far is saved; run the same command again in an hour,"
                " or add --wait to pause and carry on automatically",
                file=sys.stderr,
            )
            failures.append(f"{season}: {exc}")
            use_fastf1 = False
        except Exception as exc:
            failures.append(f"{season} schedule: {exc!r}")

    if failures:
        print(f"{len(failures)} problems:", file=sys.stderr)
        for line in failures:
            print(f"  {line}", file=sys.stderr)
    return 1 if failures else 0


def _report(issues) -> None:
    from f1lab.validate.checks import ERROR

    def line(issue) -> str:
        where = f"{issue.season} R{issue.round}" if issue.round else str(issue.season or "")
        return f"  {issue.severity:<7} {issue.check:<34} {where:<10} {issue.detail}"

    errors = [i for i in issues if i.severity == ERROR]
    warnings = [i for i in issues if i.severity != ERROR and not i.acknowledged]
    acknowledged = [i for i in issues if i.acknowledged]
    for issue in errors + warnings:
        print(line(issue))
    if acknowledged:
        print("  acknowledged (config/known_issues.yaml):")
        for issue in acknowledged:
            print(f"  {line(issue).strip()}\n      {issue.note}")
    print(
        f"validation: {len(errors)} errors, {len(warnings)} warnings, "
        f"{len(acknowledged)} acknowledged"
    )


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
    ingest.add_argument(
        "--wait",
        action="store_true",
        help="when FastF1's hourly request limit is reached, wait and carry on",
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
