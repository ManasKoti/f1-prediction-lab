"""Where data lives on disk.

Everything sits under one data directory, ./data by default, which can be
moved with the F1LAB_DATA_DIR environment variable. None of it is committed:
it can all be rebuilt from the sources.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DataPaths:
    root: Path

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def jolpica(self) -> Path:
        return self.raw / "jolpica"

    @property
    def fastf1(self) -> Path:
        return self.raw / "fastf1"

    @property
    def cache(self) -> Path:
        return self.root / "cache"

    @property
    def processed(self) -> Path:
        return self.root / "processed"

    @property
    def database(self) -> Path:
        return self.root / "f1lab.db"


def data_paths(root: str | Path | None = None) -> DataPaths:
    if root is None:
        root = os.environ.get("F1LAB_DATA_DIR", "data")
    return DataPaths(Path(root))
