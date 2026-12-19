"""Fetching session times and race-session data through FastF1.

Two things come from the F1 timing archive:

* the event schedule, with every session's start time in UTC
* for each race and sprint: the timing driver list (car number, three-letter
  code, team) and the track status changes (safety car, VSC, red flag)

The schedule is public. Race-session data needs an F1 TV account: FastF1
signs in with the F1_USERNAME and F1_PASSWORD environment variables, or asks
in the terminal, and keeps the token for later runs.

FastF1 keeps its own HTTP cache under data/cache/fastf1. What we need from
each session is also written to the raw cache as plain JSON, so processing
never needs FastF1 or the network:

    data/raw/fastf1/<season>/schedule.json
    data/raw/fastf1/<season>/<round>_<R|S>.json
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

SESSION_TYPES = {
    "Practice 1": "practice_1",
    "Practice 2": "practice_2",
    "Practice 3": "practice_3",
    "Qualifying": "qualifying",
    "Sprint Qualifying": "sprint_qualifying",
    "Sprint Shootout": "sprint_qualifying",
    "Sprint": "sprint",
    "Race": "race",
}

TRACK_STATUS = {
    "1": "clear",
    "2": "yellow",
    "4": "safety_car",
    "5": "red_flag",
    "6": "vsc",
    "7": "vsc_ending",
}


class TimingUnavailable(RuntimeError):
    """The timing archive returned no usable data for a session."""


class SignInFailed(TimingUnavailable):
    """FastF1 could not sign in to the F1 account, so no session will load."""


class RateLimited(RuntimeError):
    """FastF1's hourly request limit (500 calls) was reached."""


def _rate_limited(exc: Exception) -> RateLimited:
    return RateLimited(f"FastF1 request limit reached ({exc})")


def _fastf1(cache_dir: Path):
    import fastf1

    # FastF1 logs every lap-data repair it makes; only real errors matter here
    fastf1.set_log_level("ERROR")
    cache_dir.mkdir(parents=True, exist_ok=True)
    fastf1.Cache.configure(cache_dir=str(cache_dir))
    return fastf1


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _utc_iso(value) -> str | None:
    if value is None or pd.isna(value):
        return None
    ts = pd.Timestamp(value)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return ts.isoformat()


def schedule_records(schedule: pd.DataFrame) -> list[dict]:
    """Flatten a FastF1 event schedule into one record per session."""
    records = []
    for _, event in schedule.iterrows():
        rnd = int(event["RoundNumber"])
        if rnd == 0:
            continue
        for i in range(1, 6):
            name = event.get(f"Session{i}")
            if not isinstance(name, str) or not name or name == "None":
                continue
            records.append(
                {
                    "round": rnd,
                    "event_name": event["EventName"],
                    "event_format": event["EventFormat"],
                    "session_name": name,
                    "session_type": SESSION_TYPES.get(name),
                    "start_utc": _utc_iso(event.get(f"Session{i}DateUtc")),
                }
            )
    return records


def lap_start_times(laps: pd.DataFrame) -> pd.Series:
    """Session time (seconds) at which each lap number started for the leader."""
    if laps is None or laps.empty:
        return pd.Series(dtype=float)
    starts = laps.groupby("LapNumber")["LapStartTime"].min().dropna()
    return starts.dt.total_seconds().sort_index()


def lap_at(time_s: float, starts: pd.Series) -> int | None:
    """The lap that was under way at a session time, 0 if before lap 1.

    None if there are no lap times to place it against.
    """
    if starts.empty:
        return None
    started = starts[starts <= time_s]
    return int(started.index.max()) if len(started) else 0


def track_status_records(
    track_status: pd.DataFrame, laps: pd.DataFrame, session_start_s: float | None
) -> list[dict]:
    """One record per track status change.

    time_s is FastF1's session time. since_start_s is measured from the moment
    the session actually started, when the timing data says when that was.
    """
    starts = lap_start_times(laps)
    rows = []
    for _, row in track_status.iterrows():
        time_s = row["Time"].total_seconds()
        code = str(row["Status"])
        message = row.get("Message")
        rows.append(
            {
                "time_s": time_s,
                "since_start_s": time_s - session_start_s if session_start_s is not None else None,
                "status_code": code,
                "status": TRACK_STATUS.get(code, "unknown"),
                "message": message if isinstance(message, str) else None,
                "lap": lap_at(time_s, starts),
            }
        )
    return rows


def driver_records(results: pd.DataFrame) -> list[dict]:
    return [
        {
            "number": str(row["DriverNumber"]),
            "abbreviation": row["Abbreviation"],
            "team_name": row.get("TeamName"),
            "full_name": row.get("FullName"),
        }
        for _, row in results.iterrows()
    ]


def fetch_schedule(season: int, raw_dir: Path, cache_dir: Path, refresh: bool = False) -> Path:
    path = raw_dir / str(season) / "schedule.json"
    if path.exists() and not refresh:
        return path
    fastf1 = _fastf1(cache_dir)
    from fastf1.exceptions import RateLimitExceededError

    try:
        # the "fastf1" backend is public; the others can need a sign-in
        schedule = fastf1.get_event_schedule(season, include_testing=False, backend="fastf1")
    except RateLimitExceededError as exc:
        raise _rate_limited(exc) from exc
    record = {"season": season, "fetched_at": _now(), "sessions": schedule_records(schedule)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1), encoding="utf-8")
    return path


def fetch_race_session(
    season: int,
    rnd: int,
    session_code: str,
    raw_dir: Path,
    cache_dir: Path,
    refresh: bool = False,
) -> Path:
    """Fetch the driver list and track status for a race ('R') or sprint ('S')."""
    path = raw_dir / str(season) / f"{rnd:02d}_{session_code}.json"
    if path.exists() and not refresh:
        return path
    fastf1 = _fastf1(cache_dir)
    from fastf1.exceptions import DataNotLoadedError, F1AuthError, RateLimitExceededError

    try:
        session = fastf1.get_session(season, rnd, session_code)
        session.load(laps=True, telemetry=False, weather=False, messages=False)
    except F1AuthError as exc:
        raise SignInFailed(f"F1 account sign-in failed: {exc}") from exc
    except RateLimitExceededError as exc:
        raise _rate_limited(exc) from exc

    # FastF1 logs load failures instead of raising, so check the data arrived
    try:
        results, status = session.results, session.track_status
    except DataNotLoadedError as exc:
        raise TimingUnavailable(f"{season} round {rnd} {session_code}: no timing data") from exc
    if results is None or results.empty or status is None or status.empty:
        raise TimingUnavailable(f"{season} round {rnd} {session_code}: no timing data")
    try:
        laps = session.laps
    except DataNotLoadedError:
        laps = None  # track status is still usable, just without lap numbers

    try:
        start = session.session_start_time
        session_start_s = start.total_seconds() if start is not None and pd.notna(start) else None
    except DataNotLoadedError:
        session_start_s = None

    record = {
        "season": season,
        "round": rnd,
        "session": session_code,
        "fetched_at": _now(),
        "session_start_s": session_start_s,
        "laps_loaded": laps is not None and not laps.empty,
        "drivers": driver_records(results),
        "track_status": track_status_records(status, laps, session_start_s),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1), encoding="utf-8")
    return path


def load_raw(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
