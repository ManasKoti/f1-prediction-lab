import json

import pandas as pd
import pytest

from f1lab.ingest import fastf1_client, jolpica
from f1lab.ingest.http import FetchError, RateLimitedClient


class FakeResponse:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        return self.responses.pop(0)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(responses, **kwargs):
    clock = FakeClock()
    session = FakeSession(responses)
    client = RateLimitedClient(session=session, sleep=clock.sleep, clock=clock.time, **kwargs)
    return client, session, clock


def mrdata(total, offset, limit):
    return {"MRData": {"total": str(total), "offset": str(offset), "limit": str(limit)}}


def test_pagination_follows_offsets():
    client, session, _ = make_client(
        [
            FakeResponse(200, mrdata(250, 0, 100)),
            FakeResponse(200, mrdata(250, 100, 100)),
            FakeResponse(200, mrdata(250, 200, 100)),
        ]
    )
    pages = jolpica.fetch_pages(client, "u")
    assert len(pages) == 3
    assert [c[1]["offset"] for c in session.calls] == [0, 100, 200]


def test_requests_are_spaced_out():
    client, _, clock = make_client(
        [FakeResponse(200, mrdata(1, 0, 100)), FakeResponse(200, mrdata(1, 0, 100))],
        min_interval=0.5,
    )
    client.get_json("a")
    client.get_json("b")
    assert clock.sleeps == [0.5]


def test_429_is_retried_with_retry_after():
    client, _, clock = make_client(
        [FakeResponse(429, headers={"Retry-After": "7"}), FakeResponse(200, {"ok": True})]
    )
    assert client.get_json("u") == {"ok": True}
    assert 7.0 in clock.sleeps


def test_404_is_not_retried():
    client, session, _ = make_client([FakeResponse(404)])
    with pytest.raises(FetchError):
        client.get_json("u")
    assert len(session.calls) == 1


def test_gives_up_after_max_retries():
    client, session, _ = make_client([FakeResponse(503)] * 3, max_retries=2)
    with pytest.raises(FetchError):
        client.get_json("u")
    assert len(session.calls) == 3


def test_resource_urls():
    assert jolpica.resource_url(2026, "schedule") == f"{jolpica.BASE_URL}/2026.json"
    assert jolpica.resource_url(2026, "results") == f"{jolpica.BASE_URL}/2026/results.json"


def test_fetch_season_writes_raw_files_and_skips_cached(tmp_path):
    responses = [FakeResponse(200, mrdata(0, 0, 100)) for _ in jolpica.RESOURCES]
    client, session, _ = make_client(responses)
    written = jolpica.fetch_season(2026, tmp_path, client)
    assert len(written) == len(jolpica.RESOURCES)
    record = json.loads((tmp_path / "2026" / "results.json").read_text())
    assert record["resource"] == "results" and record["pages"][0]["total"] == "0"

    assert jolpica.fetch_season(2026, tmp_path, client) == []
    assert len(session.calls) == len(jolpica.RESOURCES)


def test_merge_races_joins_a_race_split_across_pages():
    record = {
        "pages": [
            {
                "RaceTable": {
                    "Races": [
                        {"round": "1", "Results": [1, 2]},
                        {"round": "2", "Results": [3]},
                    ]
                }
            },
            {"RaceTable": {"Races": [{"round": "2", "Results": [4, 5]}]}},
        ]
    }
    races = jolpica.merge_races(record, "Results")
    assert [r["round"] for r in races] == ["1", "2"]
    assert races[1]["Results"] == [3, 4, 5]


def test_schedule_records_skip_testing_and_empty_sessions():
    schedule = pd.DataFrame(
        [
            {
                "RoundNumber": 0,
                "EventName": "Testing",
                "EventFormat": "testing",
                "Session1": "Day 1",
                "Session1DateUtc": pd.Timestamp("2026-02-24 07:00"),
            },
            {
                "RoundNumber": 1,
                "EventName": "Bahrain Grand Prix",
                "EventFormat": "sprint_qualifying",
                "Session1": "Practice 1",
                "Session1DateUtc": pd.Timestamp("2026-03-12 11:30"),
                "Session2": "Sprint Qualifying",
                "Session2DateUtc": pd.Timestamp("2026-03-12 15:30"),
                "Session3": "None",
                "Session3DateUtc": pd.NaT,
            },
        ]
    )
    records = fastf1_client.schedule_records(schedule)
    assert [r["session_type"] for r in records] == ["practice_1", "sprint_qualifying"]
    assert records[0]["start_utc"] == "2026-03-12T11:30:00+00:00"


def test_track_status_events_get_lap_numbers():
    laps = pd.DataFrame(
        {
            "LapNumber": [1, 1, 2, 2, 3],
            "LapStartTime": pd.to_timedelta([100, 101, 190, 192, 280], unit="s"),
        }
    )
    status = pd.DataFrame(
        {
            "Time": pd.to_timedelta([50, 200, 300], unit="s"),
            "Status": ["1", "4", "1"],
            "Message": ["AllClear", "SCDeployed", float("nan")],
        }
    )
    rows = fastf1_client.track_status_records(status, laps, session_start_s=40.0)
    assert [r["lap"] for r in rows] == [0, 2, 3]
    assert [r["status"] for r in rows] == ["clear", "safety_car", "clear"]
    assert [r["since_start_s"] for r in rows] == [10.0, 160.0, 260.0]
    assert rows[2]["message"] is None


def test_track_status_without_session_start():
    laps = pd.DataFrame({"LapNumber": [1], "LapStartTime": pd.to_timedelta([100], unit="s")})
    status = pd.DataFrame(
        {"Time": pd.to_timedelta([150], unit="s"), "Status": ["4"], "Message": ["SCDeployed"]}
    )
    (row,) = fastf1_client.track_status_records(status, laps, session_start_s=None)
    assert row["since_start_s"] is None and row["lap"] == 1


def test_track_status_without_lap_data_has_no_lap_numbers():
    status = pd.DataFrame(
        {"Time": pd.to_timedelta([150], unit="s"), "Status": ["4"], "Message": ["SCDeployed"]}
    )
    (row,) = fastf1_client.track_status_records(status, None, session_start_s=None)
    assert row["lap"] is None
