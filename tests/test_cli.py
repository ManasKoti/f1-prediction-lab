from pathlib import Path

import pandas as pd

from f1lab import __version__
from f1lab.cli import main, parse_range

CONFIG = Path(__file__).resolve().parents[1] / "config"


def test_info(monkeypatch, capsys):
    monkeypatch.setenv("F1LAB_CONFIG_DIR", str(CONFIG))
    assert main(["info"]) == 0
    out = capsys.readouterr().out
    assert __version__ in out
    assert "2018-2027" in out


def test_info_with_missing_config(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("F1LAB_CONFIG_DIR", str(tmp_path))
    assert main(["info"]) == 1
    assert "missing config file" in capsys.readouterr().err


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert "usage: f1lab" in capsys.readouterr().out


def test_parse_range():
    assert parse_range("2026") == [2026]
    assert parse_range("2018-2020,2023") == [2018, 2019, 2020, 2023]


def test_build_db_and_validate(season_cache, capsys):
    root = str(season_cache.root)
    assert main(["build-db", "--data-dir", root]) == 0
    out = capsys.readouterr().out
    assert "validation: 0 errors" in out
    assert season_cache.database.exists()
    issues = pd.read_parquet(season_cache.processed / "data_issues.parquet")
    assert set(issues["severity"]) == {"warning"}

    assert main(["validate", "--data-dir", root]) == 0


def test_build_db_refuses_bad_data(season_cache, capsys):
    path = season_cache.jolpica / "2025" / "results.json"
    path.write_text(path.read_text().replace('"position": "2"', '"position": "1"'))
    assert main(["build-db", "--data-dir", str(season_cache.root)]) == 1
    assert not season_cache.database.exists()
    assert main(["build-db", "--data-dir", str(season_cache.root), "--allow-errors"]) == 0


def _fake_ingest(monkeypatch, season_cache, race_session):
    from f1lab.ingest import fastf1_client, jolpica

    calls = {"race": []}
    monkeypatch.setattr(jolpica, "fetch_season", lambda *a, **k: [])
    monkeypatch.setattr(fastf1_client, "fetch_schedule", lambda *a, **k: None)

    def fake_race(season, rnd, code, *a, **k):
        calls["race"].append((season, rnd, code))
        return race_session(season, rnd, code)

    monkeypatch.setattr(fastf1_client, "fetch_race_session", fake_race)
    return calls


def test_ingest_skips_timing_by_default(monkeypatch, season_cache):
    calls = _fake_ingest(monkeypatch, season_cache, lambda *a: None)
    assert main(["ingest", "--season", "2025", "--data-dir", str(season_cache.root)]) == 0
    assert calls["race"] == []


def test_ingest_with_timing_fetches_races_and_sprints(monkeypatch, season_cache):
    calls = _fake_ingest(monkeypatch, season_cache, lambda *a: None)
    args = ["ingest", "--season", "2025", "--timing", "--data-dir", str(season_cache.root)]
    assert main(args) == 0
    # in weekend order: the sprint comes before the race
    assert calls["race"] == [(2025, 1, "R"), (2025, 2, "S"), (2025, 2, "R")]


def test_ingest_stops_timing_when_sign_in_fails(monkeypatch, season_cache, capsys):
    from f1lab.ingest.fastf1_client import SignInFailed

    def refuse(*a):
        raise SignInFailed("F1 account sign-in failed: no credentials")

    calls = _fake_ingest(monkeypatch, season_cache, refuse)
    args = ["ingest", "--season", "2025", "--timing", "--data-dir", str(season_cache.root)]
    assert main(args) == 1
    assert calls["race"] == [(2025, 1, "R")]
    assert "sign-in failed" in capsys.readouterr().err


def test_ingest_carries_on_past_a_bad_session(monkeypatch, season_cache, capsys):
    def flaky(season, rnd, code):
        if rnd == 1:
            raise ValueError("broken session")

    calls = _fake_ingest(monkeypatch, season_cache, flaky)
    args = ["ingest", "--season", "2025", "--timing", "--data-dir", str(season_cache.root)]
    assert main(args) == 1
    assert calls["race"] == [(2025, 1, "R"), (2025, 2, "S"), (2025, 2, "R")]
    err = capsys.readouterr().err
    assert "1 problems" in err and "2025 R1 R" in err


def test_ingest_stops_fastf1_at_the_rate_limit(monkeypatch, season_cache, capsys):
    from f1lab.ingest.fastf1_client import RateLimited

    def limited(season, rnd, code):
        if rnd == 2:
            raise RateLimited("FastF1 request limit reached")

    calls = _fake_ingest(monkeypatch, season_cache, limited)
    args = ["ingest", "--season", "2025", "--timing", "--data-dir", str(season_cache.root)]
    assert main(args) == 1
    assert calls["race"] == [(2025, 1, "R"), (2025, 2, "S")]
    assert "run the same command again in an hour" in capsys.readouterr().err


def test_ingest_waits_out_the_rate_limit(monkeypatch, season_cache):
    from f1lab.ingest.fastf1_client import RateLimited

    attempts = []

    def limited_once(season, rnd, code):
        attempts.append((rnd, code))
        if len(attempts) == 2:
            raise RateLimited("FastF1 request limit reached")

    sleeps = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    _fake_ingest(monkeypatch, season_cache, limited_once)
    args = [
        "ingest",
        "--season",
        "2025",
        "--timing",
        "--wait",
        "--data-dir",
        str(season_cache.root),
    ]
    assert main(args) == 0
    assert len(sleeps) == 1
    assert attempts == [(1, "R"), (2, "S"), (2, "S"), (2, "R")]


def test_ingest_carries_on_past_a_failed_schedule(monkeypatch, season_cache, capsys):
    from f1lab.ingest import fastf1_client

    _fake_ingest(monkeypatch, season_cache, lambda *a: None)

    def broken(*a, **k):
        raise OSError("connection reset")

    monkeypatch.setattr(fastf1_client, "fetch_schedule", broken)
    assert main(["ingest", "--season", "2025", "--data-dir", str(season_cache.root)]) == 1
    assert "2025 schedule" in capsys.readouterr().err
