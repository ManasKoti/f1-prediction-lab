"""Checks on the processed tables.

Errors mean the data can't be trusted and nothing should be built on it.
Warnings are things worth a look that have legitimate explanations, such as
half points after a shortened race or a status that isn't in the map yet.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from f1lab.config import ConfigError, Season, load_seasons, load_yaml
from f1lab.store.status import StatusMap

ERROR = "error"
WARNING = "warning"

SESSION_TIME_TOLERANCE = pd.Timedelta(minutes=10)


@dataclass(frozen=True)
class Issue:
    severity: str
    check: str
    season: int | None
    round: int | None
    detail: str
    acknowledged: bool = False
    note: str | None = None


def _by_round(df: pd.DataFrame):
    if df.empty:
        return []
    return df.groupby(["season", "round"], sort=True)


def check_positions(df: pd.DataFrame, table: str) -> list[Issue]:
    issues = []
    for (season, rnd), group in _by_round(df):
        positions = sorted(group["position"])
        if positions != list(range(1, len(positions) + 1)):
            issues.append(
                Issue(ERROR, f"{table}.positions", season, rnd, f"positions are {positions}")
            )
        dupes = group["driver_id"][group["driver_id"].duplicated()].tolist()
        if dupes:
            issues.append(
                Issue(ERROR, f"{table}.duplicate_driver", season, rnd, f"listed twice: {dupes}")
            )
    return issues


def check_car_count(df: pd.DataFrame, table: str, seasons: dict[int, Season]) -> list[Issue]:
    issues = []
    for (season, rnd), group in _by_round(df):
        expected = seasons[season].cars if season in seasons else None
        if expected and len(group) != expected:
            issues.append(
                Issue(
                    WARNING,
                    f"{table}.car_count",
                    season,
                    rnd,
                    f"{len(group)} entries, expected {expected}",
                )
            )
    return issues


def check_grid(df: pd.DataFrame, table: str) -> list[Issue]:
    issues = []
    for (season, rnd), group in _by_round(df):
        grid = group["grid"].dropna()
        grid = grid[grid > 0]
        dupes = sorted(set(grid[grid.duplicated()].astype(int)))
        if dupes:
            issues.append(
                Issue(ERROR, f"{table}.grid", season, rnd, f"grid slots used twice: {dupes}")
            )
    return issues


def check_points(df: pd.DataFrame, table: str, seasons: dict[int, Season]) -> list[Issue]:
    sprint = table == "sprint_results"
    issues = []
    for (season, rnd), group in _by_round(df):
        if season not in seasons:
            continue
        system = seasons[season].points
        wrong = []
        for row in group.itertuples():
            if not row.classified:
                expected = 0
            elif sprint:
                expected = system.sprint_points(row.position)
            else:
                expected = system.race_points(row.position)
                if system.fastest_lap and row.fastest_lap_rank == 1 and row.position <= 10:
                    expected += system.fastest_lap
            if abs(row.points - expected) > 1e-9:
                wrong.append(f"{row.driver_id} {row.points:g} (table {expected})")
        if wrong:
            issues.append(
                Issue(
                    WARNING,
                    f"{table}.points",
                    season,
                    rnd,
                    "points differ from the standard table: " + ", ".join(wrong),
                )
            )
    return issues


def check_statuses(df: pd.DataFrame, table: str, statuses: StatusMap) -> list[Issue]:
    if df.empty:
        return []
    issues = []
    for status in sorted(df["status"].dropna().unique()):
        if statuses.lookup(status) is None:
            first = df[df["status"] == status].iloc[0]
            issues.append(
                Issue(
                    WARNING,
                    f"{table}.unmapped_status",
                    int(first["season"]),
                    int(first["round"]),
                    f"status '{status}' is not in config/status_map.yaml",
                )
            )
    return issues


def check_references(
    df: pd.DataFrame,
    table: str,
    drivers: pd.DataFrame,
    constructors: pd.DataFrame,
    lineage: set[str],
) -> list[Issue]:
    if df.empty:
        return []
    issues = []
    known_drivers = set(drivers["driver_id"]) if not drivers.empty else set()
    known_teams = set(constructors["constructor_id"]) if not constructors.empty else set()
    for driver_id in sorted(set(df["driver_id"]) - known_drivers):
        issues.append(
            Issue(ERROR, f"{table}.unknown_driver", None, None, f"'{driver_id}' not in drivers")
        )
    for team in sorted(set(df["constructor_id"]) - known_teams):
        issues.append(
            Issue(
                ERROR, f"{table}.unknown_constructor", None, None, f"'{team}' not in constructors"
            )
        )
    for team in sorted(set(df["constructor_id"]) - lineage):
        issues.append(
            Issue(
                WARNING,
                f"{table}.no_lineage",
                None,
                None,
                f"'{team}' is not in config/constructor_lineage.yaml",
            )
        )
    return issues


def check_sessions(events: pd.DataFrame, sessions: pd.DataFrame) -> list[Issue]:
    issues = []
    if events.empty:
        return issues
    races = sessions[sessions["session_type"] == "race"] if not sessions.empty else sessions
    timed = set()
    if not races.empty:
        rows = races[["season", "round", "start_utc"]].itertuples(index=False)
        timed = {(season, rnd) for season, rnd, start in rows if pd.notna(start)}
    for season, rnd in events[["season", "round"]].itertuples(index=False):
        if (season, rnd) not in timed:
            issues.append(Issue(WARNING, "sessions.race_time", season, rnd, "no race start time"))
    return issues


def check_session_times(sessions: pd.DataFrame, ff1_sessions: pd.DataFrame) -> list[Issue]:
    """Jolpica and the F1 timing archive should agree on session start times."""
    if sessions.empty or ff1_sessions.empty:
        return []
    keys = ["season", "round", "session_type"]
    ff1 = ff1_sessions.dropna(subset=["session_type"])[keys + ["start_utc"]]
    merged = sessions.merge(ff1, on=keys, suffixes=("", "_ff1"))
    issues = []
    for row in merged.itertuples():
        if pd.isna(row.start_utc) or pd.isna(row.start_utc_ff1):
            continue
        gap = abs(row.start_utc - row.start_utc_ff1)
        if gap > SESSION_TIME_TOLERANCE:
            issues.append(
                Issue(
                    WARNING,
                    "sessions.cross_check",
                    row.season,
                    row.round,
                    f"{row.session_type}: Jolpica {row.start_utc}, timing archive "
                    f"{row.start_utc_ff1}",
                )
            )
    return issues


def check_timing_drivers(
    ff1_drivers: pd.DataFrame,
    race: pd.DataFrame,
    sprint: pd.DataFrame,
    drivers: pd.DataFrame,
) -> list[Issue]:
    """Car numbers and driver codes in the timing archive must match Jolpica."""
    if ff1_drivers.empty or drivers.empty:
        return []
    codes = drivers.set_index("driver_id")["code"].to_dict()
    issues = []
    for (season, rnd, session), group in ff1_drivers.groupby(["season", "round", "session"]):
        results = race if session == "R" else sprint
        if results.empty:
            continue
        rows = results[(results["season"] == season) & (results["round"] == rnd)]
        by_number = dict(zip(rows["number"], rows["driver_id"], strict=True))
        for row in group.itertuples():
            driver_id = by_number.get(row.number)
            if driver_id is None:
                issues.append(
                    Issue(
                        WARNING,
                        "timing.unmatched_number",
                        season,
                        rnd,
                        f"{session}: car {row.number} ({row.abbreviation}) not in Jolpica results",
                    )
                )
            elif codes.get(driver_id) != row.abbreviation:
                issues.append(
                    Issue(
                        ERROR,
                        "timing.driver_mismatch",
                        season,
                        rnd,
                        f"{session}: car {row.number} is {row.abbreviation} in the timing archive "
                        f"but {driver_id} ({codes.get(driver_id)}) in Jolpica",
                    )
                )
    return issues


def check_track_status_laps(track_status: pd.DataFrame) -> list[Issue]:
    """Flag sessions where the lap data didn't load, so no change has a lap number."""
    if track_status.empty:
        return []
    issues = []
    for (season, rnd, session), group in track_status.groupby(["season", "round", "session"]):
        laps = group["lap"]
        if len(group) > 1 and (laps.isna() | (laps == 0)).all():
            issues.append(
                Issue(
                    WARNING,
                    "timing.no_lap_numbers",
                    season,
                    rnd,
                    f"{session}: lap data missing, so track status changes have no lap; "
                    "re-fetch with --refresh",
                )
            )
    return issues


def acknowledge(issues: list[Issue], config_dir: Path | None = None) -> list[Issue]:
    """Mark warnings listed in config/known_issues.yaml as acknowledged."""
    try:
        accepted = load_yaml("known_issues.yaml", config_dir).get("accepted") or []
    except ConfigError:
        return issues
    out = []
    for issue in issues:
        match = next(
            (
                a
                for a in accepted
                if issue.severity == WARNING
                and a["check"] == issue.check
                and a.get("season") == issue.season
                and a.get("round") == issue.round
                and a.get("detail_contains", "") in issue.detail
            ),
            None,
        )
        if match:
            issue = replace(issue, acknowledged=True, note=" ".join(match["note"].split()))
        out.append(issue)
    return out


def run_checks(tables: dict[str, pd.DataFrame], config_dir: Path | None = None) -> list[Issue]:
    seasons = load_seasons(config_dir)
    statuses = StatusMap.load(config_dir)
    lineage = {
        team
        for teams in load_yaml("constructor_lineage.yaml", config_dir)["lineages"].values()
        for team in teams
    }

    race = tables["race_results"]
    sprint = tables["sprint_results"]
    quali = tables["qualifying_results"]
    drivers = tables["drivers"]
    constructors = tables["constructors"]

    issues: list[Issue] = []
    for name, df in (("race_results", race), ("sprint_results", sprint)):
        issues += check_positions(df, name)
        issues += check_grid(df, name)
        issues += check_points(df, name, seasons)
        issues += check_statuses(df, name, statuses)
        issues += check_references(df, name, drivers, constructors, lineage)
    issues += check_car_count(race, "race_results", seasons)
    issues += check_positions(quali, "qualifying_results")
    issues += check_references(quali, "qualifying_results", drivers, constructors, lineage)
    issues += check_sessions(tables["events"], tables["sessions"])
    issues += check_session_times(tables["sessions"], tables["fastf1_sessions"])
    issues += check_timing_drivers(tables["fastf1_drivers"], race, sprint, drivers)
    issues += check_track_status_laps(tables["track_status"])
    return acknowledge(issues, config_dir)


def issues_frame(issues: list[Issue]) -> pd.DataFrame:
    raised_at = datetime.now(UTC).isoformat(timespec="seconds")
    rows = [asdict(i) | {"raised_at": raised_at} for i in issues]
    columns = [
        "severity",
        "check",
        "season",
        "round",
        "detail",
        "acknowledged",
        "note",
        "raised_at",
    ]
    return pd.DataFrame(rows, columns=columns)


def has_errors(issues: list[Issue]) -> bool:
    return any(i.severity == ERROR for i in issues)
