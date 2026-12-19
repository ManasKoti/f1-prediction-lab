"""Fetching season data from the Jolpica F1 API (the Ergast successor).

Each resource for a season is fetched page by page and saved to one file in
the raw cache, exactly as received:

    data/raw/jolpica/<season>/<resource>.json
    {"resource": ..., "url": ..., "fetched_at": ..., "pages": [<MRData>, ...]}

Completed seasons are only fetched once unless a refresh is asked for.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from f1lab.ingest.http import RateLimitedClient

BASE_URL = "https://api.jolpi.ca/ergast/f1"
PAGE_LIMIT = 100

# resource name -> URL path relative to the season
RESOURCES = {
    "schedule": "",
    "results": "results",
    "qualifying": "qualifying",
    "sprint": "sprint",
    "drivers": "drivers",
    "constructors": "constructors",
    "circuits": "circuits",
}


def resource_url(season: int, resource: str) -> str:
    suffix = RESOURCES[resource]
    return f"{BASE_URL}/{season}/{suffix}.json" if suffix else f"{BASE_URL}/{season}.json"


def fetch_pages(client: RateLimitedClient, url: str) -> list[dict]:
    """Fetch every page of a paginated endpoint and return the MRData blocks."""
    pages = []
    offset = 0
    while True:
        payload = client.get_json(url, params={"limit": PAGE_LIMIT, "offset": offset})
        data = payload["MRData"]
        pages.append(data)
        total = int(data["total"])
        limit = int(data["limit"])
        offset = int(data["offset"]) + limit
        if offset >= total or limit == 0:
            return pages


def raw_path(raw_dir: Path, season: int, resource: str) -> Path:
    return raw_dir / str(season) / f"{resource}.json"


def fetch_season(
    season: int,
    raw_dir: Path,
    client: RateLimitedClient | None = None,
    refresh: bool = False,
    resources: list[str] | None = None,
) -> list[Path]:
    """Download every resource for a season into the raw cache.

    Files that already exist are kept unless refresh is set. Returns the
    paths that were written.
    """
    client = client or RateLimitedClient()
    written = []
    for resource in resources or list(RESOURCES):
        path = raw_path(raw_dir, season, resource)
        if path.exists() and not refresh:
            continue
        url = resource_url(season, resource)
        pages = fetch_pages(client, url)
        record = {
            "resource": resource,
            "season": season,
            "url": url,
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "pages": pages,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=1), encoding="utf-8")
        written.append(path)
    return written


def load_raw(raw_dir: Path, season: int, resource: str) -> dict | None:
    path = raw_path(raw_dir, season, resource)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def merge_races(record: dict, result_key: str | None) -> list[dict]:
    """Join the Races lists of all pages into one list, one entry per round.

    Pagination splits by result rows, so a race can start on one page and
    continue on the next. Its rows are concatenated in page order.
    """
    races: dict[int, dict] = {}
    for page in record["pages"]:
        for race in page.get("RaceTable", {}).get("Races", []):
            rnd = int(race["round"])
            if rnd not in races:
                races[rnd] = {k: v for k, v in race.items() if k != result_key}
                if result_key:
                    races[rnd][result_key] = []
            if result_key:
                races[rnd][result_key].extend(race.get(result_key, []))
    return [races[r] for r in sorted(races)]


def merge_table(record: dict, table: str, key: str) -> list[dict]:
    """Join a flat table such as DriverTable.Drivers across pages."""
    rows = []
    for page in record["pages"]:
        rows.extend(page.get(table, {}).get(key, []))
    return rows
