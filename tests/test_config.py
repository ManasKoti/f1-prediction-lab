from pathlib import Path

import pytest

from f1lab.config import ConfigError, load_seasons, load_yaml

CONFIG = Path(__file__).resolve().parents[1] / "config"


@pytest.fixture(scope="module")
def seasons():
    return load_seasons(CONFIG)


def test_every_season_is_covered(seasons):
    assert sorted(seasons) == list(range(2018, 2028))


def test_eras(seasons):
    assert seasons[2021].era == "wide-cars"
    assert seasons[2022].era == "ground-effect"
    assert seasons[2025].era == "ground-effect"
    assert seasons[2026].era == "rules-2026"
    assert seasons[2027].era == "rules-2026"


def test_race_points(seasons):
    points = seasons[2027].points
    assert [points.race_points(p) for p in range(1, 12)] == [25, 18, 15, 12, 10, 8, 6, 4, 2, 1, 0]


def test_sprint_points(seasons):
    assert seasons[2018].points.sprint == ()
    assert seasons[2021].points.sprint == (3, 2, 1)
    assert seasons[2027].points.sprint_points(1) == 8
    assert seasons[2027].points.sprint_points(9) == 0


def test_car_counts(seasons):
    assert seasons[2025].cars == 20
    assert seasons[2026].cars == 22


def test_fastest_lap_point_years(seasons):
    awarded = [year for year, s in seasons.items() if s.points.fastest_lap]
    assert awarded == list(range(2019, 2025))


def test_checkpoints_file_has_all_three():
    data = load_yaml("checkpoints.yaml", CONFIG)
    assert set(data["checkpoints"]) == {"A", "S", "B"}


def test_duplicate_season_is_rejected(tmp_path):
    (tmp_path / "seasons.yaml").write_text(
        """
eras: [{name: e}]
points_systems:
  p: {race: [25, 18]}
seasons:
  - {from: 2020, to: 2021, era: e, points: p, cars: 20}
  - {from: 2021, era: e, points: p, cars: 20}
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="defined twice"):
        load_seasons(tmp_path)


def test_points_must_descend(tmp_path):
    (tmp_path / "seasons.yaml").write_text(
        """
eras: [{name: e}]
points_systems:
  p: {race: [18, 25]}
seasons:
  - {from: 2020, era: e, points: p, cars: 20}
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="descending"):
        load_seasons(tmp_path)
