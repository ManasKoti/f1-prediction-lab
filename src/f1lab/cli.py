"""Command-line entry point: `f1lab <command>`.

Commands are added as the matching modules are built. For now there is
`info`, which prints the version and a summary of the loaded config.
"""

from __future__ import annotations

import argparse
import sys

from f1lab import __version__
from f1lab.config import ConfigError, load_seasons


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="f1lab",
        description="F1 Prediction Lab: locked pre-race forecasts, scored after every race.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    info = sub.add_parser("info", help="show version and config summary")
    info.set_defaults(func=cmd_info)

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
