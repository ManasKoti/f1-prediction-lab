"""Shared fixtures: a small fake season written in the raw-cache format.

Season 2025, two rounds, four drivers. Round 2 is a sprint weekend. The race
results are split over two pages, with round 2 starting on the first page
and continuing on the second, the way Jolpica paginates.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from f1lab.paths import DataPaths, data_paths

CONFIG = Path(__file__).resolve().parents[1] / "config"

SEASON = 2025

DRIVERS = {
    "max_verstappen": {
        "code": "VER",
        "number": "1",
        "team": "red_bull",
        "name": ("Max", "Verstappen"),
    },
    "norris": {"code": "NOR", "number": "4", "team": "mclaren", "name": ("Lando", "Norris")},
    "piastri": {"code": "PIA", "number": "81", "team": "mclaren", "name": ("Oscar", "Piastri")},
    "tsunoda": {"code": "TSU", "number": "22", "team": "red_bull", "name": ("Yuki", "Tsunoda")},
}

TEAMS = {"red_bull": "Red Bull", "mclaren": "McLaren"}

CIRCUITS = {
    1: ("albert_park", "Albert Park Grand Prix Circuit", "Melbourne", "Australia"),
    2: ("shanghai", "Shanghai International Circuit", "Shanghai", "China"),
}

SCHEDULE = {
    1: {
        "raceName": "Australian Grand Prix",
        "date": "2025-03-16",
        "time": "04:00:00Z",
        "FirstPractice": {"date": "2025-03-14", "time": "01:30:00Z"},
        "SecondPractice": {"date": "2025-03-14", "time": "05:00:00Z"},
        "ThirdPractice": {"date": "2025-03-15", "time": "01:30:00Z"},
        "Qualifying": {"date": "2025-03-15", "time": "05:00:00Z"},
    },
    2: {
        "raceName": "Chinese Grand Prix",
        "date": "2025-03-23",
        "time": "07:00:00Z",
        "FirstPractice": {"date": "2025-03-21", "time": "03:30:00Z"},
        "SprintQualifying": {"date": "2025-03-21", "time": "07:30:00Z"},
        "Sprint": {"date": "2025-03-22", "time": "03:00:00Z"},
        "Qualifying": {"date": "2025-03-22", "time": "07:00:00Z"},
    },
}

# (driver, position, positionText, grid, status, points, fastest lap rank)
RACE = {
    1: [
        ("max_verstappen", 1, "1", 2, "Finished", 25, 1),
        ("norris", 2, "2", 1, "Finished", 18, 2),
        ("piastri", 3, "3", 3, "+1 Lap", 15, 3),
        ("tsunoda", 4, "R", 4, "Engine", 0, None),
    ],
    2: [
        ("piastri", 1, "1", 1, "Finished", 25, 2),
        ("norris", 2, "2", 3, "Finished", 18, 1),
        ("max_verstappen", 3, "3", 2, "Finished", 15, 3),
        ("tsunoda", 4, "4", 0, "Finished", 12, 4),
    ],
}

SPRINT = {
    2: [
        ("max_verstappen", 1, "1", 1, "Finished", 8, 1),
        ("piastri", 2, "2", 2, "Finished", 7, 2),
        ("norris", 3, "3", 3, "Finished", 6, 3),
        ("tsunoda", 4, "4", 4, "Finished", 5, 4),
    ],
}

QUALIFYING = {
    1: [
        ("norris", "1:15.096"),
        ("max_verstappen", "1:15.481"),
        ("piastri", "1:15.180"),
        ("tsunoda", "1:15.670"),
    ],
    2: [
        ("piastri", "1:30.641"),
        ("max_verstappen", "1:30.687"),
        ("norris", "1:30.793"),
        ("tsunoda", "1:31.111"),
    ],
}


def driver_block(driver_id: str) -> dict:
    d = DRIVERS[driver_id]
    return {
        "driverId": driver_id,
        "permanentNumber": d["number"],
        "code": d["code"],
        "givenName": d["name"][0],
        "familyName": d["name"][1],
        "dateOfBirth": "2000-01-01",
        "nationality": "Unknown",
    }


def constructor_block(team: str) -> dict:
    return {"constructorId": team, "name": TEAMS[team], "nationality": "Unknown"}


def race_header(rnd: int) -> dict:
    cid, name, locality, country = CIRCUITS[rnd]
    return {
        "season": str(SEASON),
        "round": str(rnd),
        "raceName": SCHEDULE[rnd]["raceName"],
        "Circuit": {
            "circuitId": cid,
            "circuitName": name,
            "Location": {"lat": "0", "long": "0", "locality": locality, "country": country},
        },
        "date": SCHEDULE[rnd]["date"],
        "time": SCHEDULE[rnd]["time"],
    }


def result_row(driver_id, position, text, grid, status, points, fl_rank) -> dict:
    d = DRIVERS[driver_id]
    row = {
        "number": d["number"],
        "position": str(position),
        "positionText": text,
        "points": str(points),
        "Driver": driver_block(driver_id),
        "Constructor": constructor_block(d["team"]),
        "grid": str(grid),
        "laps": "58",
        "status": status,
    }
    if fl_rank:
        row["FastestLap"] = {"rank": str(fl_rank), "lap": "40", "Time": {"time": "1:20.000"}}
    if status == "Finished":
        row["Time"] = {"millis": str(5_000_000 + position * 1000), "time": "1:23:20"}
    return row


def page(total: int, offset: int, limit: int, **tables) -> dict:
    return {"MRData": {"limit": str(limit), "offset": str(offset), "total": str(total), **tables}}


def write_record(path: Path, resource: str, pages: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "resource": resource,
        "season": SEASON,
        "url": "test",
        "fetched_at": "2025-12-01T00:00:00+00:00",
        "pages": [p["MRData"] for p in pages],
    }
    path.write_text(json.dumps(record), encoding="utf-8")


def write_season(paths: DataPaths) -> None:
    raw = paths.jolpica / str(SEASON)

    schedule = [
        race_header(r) | {k: v for k, v in SCHEDULE[r].items() if isinstance(v, dict)}
        for r in SCHEDULE
    ]
    write_record(
        raw / "schedule.json",
        "schedule",
        [page(2, 0, 100, RaceTable={"season": str(SEASON), "Races": schedule})],
    )

    rows1 = [result_row(*r) for r in RACE[1]]
    rows2 = [result_row(*r) for r in RACE[2]]
    write_record(
        raw / "results.json",
        "results",
        [
            page(
                8,
                0,
                5,
                RaceTable={
                    "Races": [
                        race_header(1) | {"Results": rows1},
                        race_header(2) | {"Results": rows2[:1]},
                    ]
                },
            ),
            page(8, 5, 5, RaceTable={"Races": [race_header(2) | {"Results": rows2[1:]}]}),
        ],
    )

    sprint_rows = [result_row(*r) for r in SPRINT[2]]
    write_record(
        raw / "sprint.json",
        "sprint",
        [page(4, 0, 100, RaceTable={"Races": [race_header(2) | {"SprintResults": sprint_rows}]})],
    )

    quali_races = []
    for rnd, rows in QUALIFYING.items():
        results = []
        for pos, (driver_id, time) in enumerate(rows, start=1):
            d = DRIVERS[driver_id]
            results.append(
                {
                    "number": d["number"],
                    "position": str(pos),
                    "Driver": driver_block(driver_id),
                    "Constructor": constructor_block(d["team"]),
                    "Q1": time,
                    "Q2": time,
                    "Q3": time,
                }
            )
        quali_races.append(race_header(rnd) | {"QualifyingResults": results})
    write_record(
        raw / "qualifying.json", "qualifying", [page(8, 0, 100, RaceTable={"Races": quali_races})]
    )

    write_record(
        raw / "drivers.json",
        "drivers",
        [page(4, 0, 100, DriverTable={"Drivers": [driver_block(d) for d in DRIVERS]})],
    )
    write_record(
        raw / "constructors.json",
        "constructors",
        [page(2, 0, 100, ConstructorTable={"Constructors": [constructor_block(t) for t in TEAMS]})],
    )
    circuits = [race_header(r)["Circuit"] for r in CIRCUITS]
    write_record(
        raw / "circuits.json", "circuits", [page(2, 0, 100, CircuitTable={"Circuits": circuits})]
    )

    timing = paths.fastf1 / str(SEASON)
    timing.mkdir(parents=True, exist_ok=True)
    sessions = []
    for rnd, sched in SCHEDULE.items():
        names = {
            "FirstPractice": "Practice 1",
            "SecondPractice": "Practice 2",
            "ThirdPractice": "Practice 3",
            "Qualifying": "Qualifying",
            "SprintQualifying": "Sprint Qualifying",
            "Sprint": "Sprint",
        }
        types = {
            "Practice 1": "practice_1",
            "Practice 2": "practice_2",
            "Practice 3": "practice_3",
            "Qualifying": "qualifying",
            "Sprint Qualifying": "sprint_qualifying",
            "Sprint": "sprint",
        }
        for key, name in names.items():
            if key in sched:
                sessions.append(
                    {
                        "round": rnd,
                        "event_name": sched["raceName"],
                        "event_format": "sprint_qualifying"
                        if "Sprint" in sched
                        else "conventional",
                        "session_name": name,
                        "session_type": types[name],
                        "start_utc": f"{sched[key]['date']}T{sched[key]['time'][:-1]}+00:00",
                    }
                )
        sessions.append(
            {
                "round": rnd,
                "event_name": sched["raceName"],
                "event_format": "conventional",
                "session_name": "Race",
                "session_type": "race",
                "start_utc": f"{sched['date']}T{sched['time'][:-1]}+00:00",
            }
        )
    (timing / "schedule.json").write_text(
        json.dumps({"season": SEASON, "fetched_at": "x", "sessions": sessions}), encoding="utf-8"
    )

    race_session = {
        "season": SEASON,
        "round": 1,
        "session": "R",
        "fetched_at": "x",
        "t0_utc": "2025-03-16T03:55:00+00:00",
        "drivers": [
            {
                "number": d["number"],
                "abbreviation": d["code"],
                "team_name": TEAMS[d["team"]],
                "full_name": " ".join(d["name"]),
            }
            for d in DRIVERS.values()
        ],
        "track_status": [
            {
                "time_s": 300.0,
                "utc": "2025-03-16T04:00:00+00:00",
                "status_code": "1",
                "status": "clear",
                "message": "AllClear",
                "lap": 0,
            },
            {
                "time_s": 1500.0,
                "utc": "2025-03-16T04:20:00+00:00",
                "status_code": "4",
                "status": "safety_car",
                "message": "SCDeployed",
                "lap": 12,
            },
        ],
    }
    (timing / "01_R.json").write_text(json.dumps(race_session), encoding="utf-8")


@pytest.fixture
def season_cache(tmp_path, monkeypatch) -> DataPaths:
    monkeypatch.setenv("F1LAB_CONFIG_DIR", str(CONFIG))
    paths = data_paths(tmp_path / "data")
    write_season(paths)
    return paths
