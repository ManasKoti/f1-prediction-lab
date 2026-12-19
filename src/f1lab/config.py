"""Loading and checking the YAML files in config/.

The config directory defaults to ./config, relative to the working directory,
and can be overridden with the F1LAB_CONFIG_DIR environment variable.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULT_CONFIG_DIR = Path("config")


class ConfigError(ValueError):
    pass


def config_dir() -> Path:
    return Path(os.environ.get("F1LAB_CONFIG_DIR", DEFAULT_CONFIG_DIR))


def load_yaml(name: str, directory: Path | None = None) -> dict:
    path = (directory or config_dir()) / name
    if not path.exists():
        raise ConfigError(f"missing config file: {path}")
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ConfigError(f"{path} should contain a mapping at the top level")
    return data


@dataclass(frozen=True)
class PointsSystem:
    race: tuple[int, ...]
    sprint: tuple[int, ...]
    fastest_lap: int

    def race_points(self, position: int) -> int:
        return self.race[position - 1] if 1 <= position <= len(self.race) else 0

    def sprint_points(self, position: int) -> int:
        return self.sprint[position - 1] if 1 <= position <= len(self.sprint) else 0


@dataclass(frozen=True)
class Season:
    year: int
    era: str
    points: PointsSystem
    cars: int


def _check_points(name: str, values: list) -> tuple[int, ...]:
    if not all(isinstance(v, int) and v >= 0 for v in values):
        raise ConfigError(f"points system '{name}' has non-integer or negative values")
    if list(values) != sorted(values, reverse=True):
        raise ConfigError(f"points system '{name}' is not in descending order")
    return tuple(values)


def load_seasons(directory: Path | None = None) -> dict[int, Season]:
    """Expand the season ranges in seasons.yaml into one Season per year."""
    data = load_yaml("seasons.yaml", directory)

    systems: dict[str, PointsSystem] = {}
    for name, spec in data["points_systems"].items():
        systems[name] = PointsSystem(
            race=_check_points(f"{name}.race", spec["race"]),
            sprint=_check_points(f"{name}.sprint", spec.get("sprint", [])),
            fastest_lap=int(spec.get("fastest_lap", 0)),
        )

    eras = {era["name"]: era for era in data["eras"]}

    seasons: dict[int, Season] = {}
    for block in data["seasons"]:
        first, last = block["from"], block.get("to", block["from"])
        if block["era"] not in eras:
            raise ConfigError(f"unknown era '{block['era']}' for {first}-{last}")
        if block["points"] not in systems:
            raise ConfigError(f"unknown points system '{block['points']}' for {first}-{last}")
        for year in range(first, last + 1):
            if year in seasons:
                raise ConfigError(f"season {year} is defined twice")
            seasons[year] = Season(
                year=year,
                era=block["era"],
                points=systems[block["points"]],
                cars=int(block["cars"]),
            )
    return seasons
