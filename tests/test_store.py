import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from f1lab.store import tables
from f1lab.store.build import build_db, build_processed, load_processed
from f1lab.store.status import StatusMap

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"


@pytest.fixture
def processed(season_cache):
    return build_processed(season_cache)


def test_tables_have_expected_rows(processed):
    assert len(processed["events"]) == 2
    assert len(processed["race_results"]) == 8
    assert len(processed["sprint_results"]) == 4
    assert len(processed["qualifying_results"]) == 8
    assert len(processed["drivers"]) == 4
    assert len(processed["entries"]) == 8


def test_race_split_across_pages_is_complete(processed):
    r2 = processed["race_results"].query("round == 2").sort_values("position")
    assert r2["driver_id"].tolist() == ["piastri", "norris", "max_verstappen", "tsunoda"]


def test_result_fields(processed):
    r1 = processed["race_results"].query("round == 1").set_index("driver_id")
    assert r1.loc["tsunoda", "classified"] == False  # noqa: E712
    assert r1.loc["tsunoda", "status_category"] == "mechanical"
    assert r1.loc["piastri", "status_category"] == "finished"
    assert r1.loc["max_verstappen", "points"] == 25
    assert r1.loc["max_verstappen", "fastest_lap_rank"] == 1


def test_event_formats_and_sessions(processed):
    events = processed["events"].set_index("round")
    assert events.loc[1, "format"] == "standard"
    assert events.loc[2, "format"] == "sprint"

    sessions = processed["sessions"]
    r2 = sessions.query("round == 2").set_index("session_type")["start_utc"]
    assert set(r2.index) == {"practice_1", "sprint_qualifying", "sprint", "qualifying", "race"}
    assert r2["race"] == pd.Timestamp("2025-03-23 07:00", tz="UTC")


def test_qualifying_times_in_ms(processed):
    q = processed["qualifying_results"].query("round == 1").set_index("driver_id")
    assert q.loc["norris", "q3_ms"] == 75096


def test_timing_tables(processed):
    assert len(processed["fastf1_drivers"]) == 4
    status = processed["track_status"]
    assert status["status"].tolist() == ["clear", "safety_car"]
    assert status["lap"].tolist() == [0, 12]


def test_build_is_deterministic(season_cache, processed):
    again = build_processed(season_cache, write=False)
    for name, df in processed.items():
        pd.testing.assert_frame_equal(df, again[name])


def test_parquet_round_trip(season_cache, processed):
    loaded = load_processed(season_cache)
    pd.testing.assert_frame_equal(processed["race_results"], loaded["race_results"])


def test_database(season_cache, processed):
    path = build_db(season_cache, processed)
    conn = sqlite3.connect(path)
    try:
        (count,) = conn.execute("SELECT COUNT(*) FROM race_results").fetchone()
        (start,) = conn.execute(
            "SELECT start_utc FROM sessions WHERE round = 1 AND session_type = 'race'"
        ).fetchone()
    finally:
        conn.close()
    assert count == 8
    assert start == "2025-03-16T04:00:00+00:00"


def test_lap_time_parsing():
    assert tables.lap_time_ms("1:29.708") == 89708
    assert tables.lap_time_ms("59.100") == 59100
    assert pd.isna(tables.lap_time_ms(""))


def test_status_map(monkeypatch):
    statuses = StatusMap(
        {"finished": ["Finished"], "mechanical": ["Engine"]}, {"finished": [r"^\+\d+ laps?$"]}
    )
    assert statuses.lookup("finished") == "finished"
    assert statuses.lookup("+2 Laps") == "finished"
    assert statuses.lookup("ENGINE") == "mechanical"
    assert statuses.lookup("Alien abduction") is None
    assert statuses.category("Alien abduction") == "other"


def test_corrections_fix_session_times(season_cache, tmp_path):
    import shutil

    from f1lab.store.build import apply_corrections

    config = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, config)
    (config / "corrections.yaml").write_text(
        """
session_times:
  - {season: 2025, round: 1, session_type: race, start_utc: "2025-03-16T05:00:00Z", note: test}
""",
        encoding="utf-8",
    )
    tables_ = build_processed(season_cache, write=False)
    assert apply_corrections(tables_, config) == ["2025 R1 race start time"]
    sessions = tables_["sessions"].set_index(["round", "session_type"])["start_utc"]
    assert sessions[(1, "race")] == pd.Timestamp("2025-03-16 05:00", tz="UTC")
    assert sessions[(2, "race")] == pd.Timestamp("2025-03-23 07:00", tz="UTC")
