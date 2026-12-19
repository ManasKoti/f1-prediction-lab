"""Turning raw cache files into clean tables.

Each function takes the raw records for one season and returns a DataFrame
with typed columns. Times are UTC, lap times are milliseconds, and IDs are
Jolpica's text IDs.
"""

from __future__ import annotations

import pandas as pd

from f1lab.ingest import jolpica
from f1lab.store.status import StatusMap

# Jolpica schedule keys -> our session types
JOLPICA_SESSIONS = {
    "FirstPractice": "practice_1",
    "SecondPractice": "practice_2",
    "ThirdPractice": "practice_3",
    "SprintQualifying": "sprint_qualifying",
    "SprintShootout": "sprint_qualifying",
    "Sprint": "sprint",
    "Qualifying": "qualifying",
}


def _utc(date: str | None, time: str | None) -> pd.Timestamp:
    if not date or not time:
        return pd.NaT
    return pd.Timestamp(f"{date}T{time.rstrip('Z')}", tz="UTC")


def lap_time_ms(text: str | None) -> float:
    """'1:29.708' -> 89708.0; empty or missing -> NaN."""
    if not text:
        return float("nan")
    minutes, _, seconds = text.rpartition(":")
    return round((int(minutes or 0) * 60 + float(seconds)) * 1000)


def _int_or_none(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def events(season: int, schedule: dict) -> pd.DataFrame:
    rows = []
    for race in jolpica.merge_races(schedule, None):
        rows.append(
            {
                "season": season,
                "round": int(race["round"]),
                "event_name": race["raceName"],
                "circuit_id": race["Circuit"]["circuitId"],
                "race_date": race["date"],
                "format": "sprint" if "Sprint" in race else "standard",
            }
        )
    return pd.DataFrame(rows)


def sessions(season: int, schedule: dict) -> pd.DataFrame:
    rows = []
    for race in jolpica.merge_races(schedule, None):
        rnd = int(race["round"])
        for key, session_type in JOLPICA_SESSIONS.items():
            if key in race:
                start = _utc(race[key].get("date"), race[key].get("time"))
                rows.append(
                    {
                        "season": season,
                        "round": rnd,
                        "session_type": session_type,
                        "start_utc": start,
                    }
                )
        rows.append(
            {
                "season": season,
                "round": rnd,
                "session_type": "race",
                "start_utc": _utc(race.get("date"), race.get("time")),
            }
        )
    df = pd.DataFrame(rows)
    if not df.empty:
        df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    return df


def circuits(record: dict) -> pd.DataFrame:
    rows = []
    for c in jolpica.merge_table(record, "CircuitTable", "Circuits"):
        loc = c.get("Location", {})
        rows.append(
            {
                "circuit_id": c["circuitId"],
                "name": c["circuitName"],
                "locality": loc.get("locality"),
                "country": loc.get("country"),
                "lat": float(loc["lat"]) if loc.get("lat") else None,
                "lon": float(loc["long"]) if loc.get("long") else None,
            }
        )
    return pd.DataFrame(rows)


def drivers(record: dict) -> pd.DataFrame:
    rows = []
    for d in jolpica.merge_table(record, "DriverTable", "Drivers"):
        rows.append(
            {
                "driver_id": d["driverId"],
                "code": d.get("code"),
                "permanent_number": _int_or_none(d.get("permanentNumber")),
                "given_name": d.get("givenName"),
                "family_name": d.get("familyName"),
                "date_of_birth": d.get("dateOfBirth"),
                "nationality": d.get("nationality"),
            }
        )
    return pd.DataFrame(rows)


def constructors(record: dict) -> pd.DataFrame:
    rows = [
        {
            "constructor_id": c["constructorId"],
            "name": c["name"],
            "nationality": c.get("nationality"),
        }
        for c in jolpica.merge_table(record, "ConstructorTable", "Constructors")
    ]
    return pd.DataFrame(rows)


def _results(season: int, record: dict, key: str, statuses: StatusMap) -> pd.DataFrame:
    rows = []
    for race in jolpica.merge_races(record, key):
        rnd = int(race["round"])
        for r in race[key]:
            position_text = r.get("positionText", "")
            fastest = r.get("FastestLap", {})
            time = r.get("Time", {})
            rows.append(
                {
                    "season": season,
                    "round": rnd,
                    "driver_id": r["Driver"]["driverId"],
                    "constructor_id": r["Constructor"]["constructorId"],
                    "number": str(r.get("number", "")),
                    "position": int(r["position"]),
                    "position_text": position_text,
                    "classified": position_text.isdigit(),
                    "grid": _int_or_none(r.get("grid")),
                    "laps": _int_or_none(r.get("laps")),
                    "status": r.get("status"),
                    "status_category": statuses.category(r.get("status")),
                    "points": float(r.get("points", 0)),
                    "time_ms": _int_or_none(time.get("millis")),
                    "fastest_lap_rank": _int_or_none(fastest.get("rank")),
                }
            )
    return pd.DataFrame(rows)


def race_results(season: int, record: dict, statuses: StatusMap) -> pd.DataFrame:
    return _results(season, record, "Results", statuses)


def sprint_results(season: int, record: dict, statuses: StatusMap) -> pd.DataFrame:
    return _results(season, record, "SprintResults", statuses)


def qualifying_results(season: int, record: dict) -> pd.DataFrame:
    rows = []
    for race in jolpica.merge_races(record, "QualifyingResults"):
        rnd = int(race["round"])
        for q in race["QualifyingResults"]:
            rows.append(
                {
                    "season": season,
                    "round": rnd,
                    "driver_id": q["Driver"]["driverId"],
                    "constructor_id": q["Constructor"]["constructorId"],
                    "number": str(q.get("number", "")),
                    "position": int(q["position"]),
                    "q1_ms": lap_time_ms(q.get("Q1")),
                    "q2_ms": lap_time_ms(q.get("Q2")),
                    "q3_ms": lap_time_ms(q.get("Q3")),
                }
            )
    return pd.DataFrame(rows)


def entries(race: pd.DataFrame, qualifying: pd.DataFrame, sprint: pd.DataFrame) -> pd.DataFrame:
    """Who drove which car in each round, from every session that lists them."""
    cols = ["season", "round", "driver_id", "constructor_id", "number"]
    frames = [df[cols] for df in (race, qualifying, sprint) if not df.empty]
    if not frames:
        return pd.DataFrame(columns=cols)
    combined = pd.concat(frames, ignore_index=True)
    return combined.drop_duplicates(["season", "round", "driver_id"]).sort_values(
        ["season", "round", "number"], ignore_index=True
    )


def fastf1_sessions(season: int, record: dict) -> pd.DataFrame:
    df = pd.DataFrame(record.get("sessions", []))
    if df.empty:
        return df
    df.insert(0, "season", season)
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    return df


def fastf1_drivers(record: dict) -> pd.DataFrame:
    df = pd.DataFrame(record.get("drivers", []))
    if df.empty:
        return df
    df.insert(0, "session", record["session"])
    df.insert(0, "round", record["round"])
    df.insert(0, "season", record["season"])
    return df


def track_status(record: dict) -> pd.DataFrame:
    df = pd.DataFrame(record.get("track_status", []))
    if df.empty:
        return df
    df.insert(0, "session", record["session"])
    df.insert(0, "round", record["round"])
    df.insert(0, "season", record["season"])
    df["utc"] = pd.to_datetime(df["utc"], utc=True)
    return df
