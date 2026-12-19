from pathlib import Path

import pandas as pd
import pytest

from f1lab.store.build import build_processed
from f1lab.validate.checks import ERROR, WARNING, run_checks

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"


@pytest.fixture
def processed(season_cache):
    return build_processed(season_cache, write=False)


def checks(issues, severity=None):
    return {i.check for i in issues if severity is None or i.severity == severity}


def test_clean_season_has_no_errors(processed):
    issues = run_checks(processed)
    assert checks(issues, ERROR) == set()
    # the fixture has 4 cars, not 20
    assert checks(issues, WARNING) == {"race_results.car_count"}


def test_duplicate_position_is_an_error(processed):
    race = processed["race_results"]
    race.loc[(race["round"] == 1) & (race["driver_id"] == "norris"), "position"] = 1
    assert "race_results.positions" in checks(run_checks(processed), ERROR)


def test_duplicate_grid_slot_is_an_error(processed):
    race = processed["race_results"]
    race.loc[(race["round"] == 1) & (race["driver_id"] == "piastri"), "grid"] = 1
    assert "race_results.grid" in checks(run_checks(processed), ERROR)


def test_pit_lane_starts_share_grid_zero(processed):
    race = processed["race_results"]
    race.loc[(race["round"] == 2) & (race["driver_id"] == "norris"), "grid"] = 0
    assert "race_results.grid" not in checks(run_checks(processed))


def test_unknown_driver_is_an_error(processed):
    race = processed["race_results"]
    race.loc[race.index[0], "driver_id"] = "nobody"
    assert "race_results.unknown_driver" in checks(run_checks(processed), ERROR)


def test_points_mismatch_is_a_warning(processed):
    race = processed["race_results"]
    race.loc[(race["round"] == 1) & (race["driver_id"] == "norris"), "points"] = 9
    issues = [i for i in run_checks(processed) if i.check == "race_results.points"]
    assert len(issues) == 1 and issues[0].severity == WARNING
    assert "norris 9" in issues[0].detail


def test_unmapped_status_is_a_warning(processed):
    race = processed["race_results"]
    race.loc[race.index[0], "status"] = "Alien abduction"
    assert "race_results.unmapped_status" in checks(run_checks(processed), WARNING)


def test_unknown_constructor_lineage_is_a_warning(processed):
    processed["race_results"].loc[0, "constructor_id"] = "brawn"
    processed["constructors"].loc[len(processed["constructors"])] = ["brawn", "Brawn", "British"]
    assert "race_results.no_lineage" in checks(run_checks(processed), WARNING)


def test_timing_driver_mismatch_is_an_error(processed):
    ff1 = processed["fastf1_drivers"]
    ff1.loc[ff1["number"] == "4", "abbreviation"] = "XXX"
    assert "timing.driver_mismatch" in checks(run_checks(processed), ERROR)


def test_session_time_disagreement_is_a_warning(processed):
    ff1 = processed["fastf1_sessions"]
    mask = (ff1["round"] == 1) & (ff1["session_type"] == "qualifying")
    ff1.loc[mask, "start_utc"] = ff1.loc[mask, "start_utc"] + pd.Timedelta(hours=1)
    assert "sessions.cross_check" in checks(run_checks(processed), WARNING)


def test_session_without_lap_numbers_is_flagged(processed):
    processed["track_status"]["lap"] = None
    issues = [i for i in run_checks(processed) if i.check == "timing.no_lap_numbers"]
    assert len(issues) == 1 and issues[0].round == 1


def test_known_issues_are_acknowledged(processed, tmp_path):
    import shutil

    config = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, config)
    (config / "known_issues.yaml").write_text(
        """
accepted:
  - check: race_results.car_count
    season: 2025
    round: 1
    note: >
      Test fixture with four cars.
""",
        encoding="utf-8",
    )
    issues = [i for i in run_checks(processed, config) if i.check == "race_results.car_count"]
    by_round = {i.round: i for i in issues}
    assert by_round[1].acknowledged and by_round[1].note == "Test fixture with four cars."
    assert not by_round[2].acknowledged


def test_errors_cannot_be_acknowledged(processed, tmp_path):
    import shutil

    race = processed["race_results"]
    race.loc[(race["round"] == 1) & (race["driver_id"] == "piastri"), "grid"] = 1
    config = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, config)
    (config / "known_issues.yaml").write_text(
        "accepted:\n  - {check: race_results.grid, season: 2025, round: 1, note: no}\n",
        encoding="utf-8",
    )
    (issue,) = [i for i in run_checks(processed, config) if i.check == "race_results.grid"]
    assert not issue.acknowledged
