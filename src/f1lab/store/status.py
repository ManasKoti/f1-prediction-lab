"""Finishing status text -> category, using config/status_map.yaml."""

from __future__ import annotations

import re
from pathlib import Path

from f1lab.config import load_yaml

CATEGORIES = ("finished", "mechanical", "incident", "disqualified", "did_not_start", "other")


class StatusMap:
    def __init__(self, statuses: dict[str, list[str]], patterns: dict[str, list[str]]):
        self._exact = {}
        for category, names in statuses.items():
            if category not in CATEGORIES:
                raise ValueError(f"unknown status category '{category}'")
            for name in names:
                self._exact[name.strip().lower()] = category
        self._patterns = [
            (re.compile(p, re.IGNORECASE), category)
            for category, items in patterns.items()
            for p in items
        ]

    @classmethod
    def load(cls, directory: Path | None = None) -> StatusMap:
        data = load_yaml("status_map.yaml", directory)
        return cls(data.get("statuses", {}), data.get("patterns", {}))

    def lookup(self, status: str | None) -> str | None:
        """Category for a status, or None if the status isn't mapped."""
        if not status:
            return None
        key = status.strip().lower()
        if key in self._exact:
            return self._exact[key]
        for pattern, category in self._patterns:
            if pattern.search(key):
                return category
        return None

    def category(self, status: str | None) -> str:
        return self.lookup(status) or "other"
