"""Building the processed tables and the SQLite database from the raw cache.

    raw cache  ->  data/processed/<table>.parquet  ->  data/f1lab.db

Both steps are deterministic: running them twice on the same raw cache gives
the same tables. The database is a convenience for querying and is always
rebuilt from the Parquet files, never edited.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from f1lab.config import ConfigError, load_yaml
from f1lab.ingest import fastf1_client, jolpica
from f1lab.paths import DataPaths
from f1lab.store import tables
from f1lab.store.status import StatusMap

TABLE_KEYS = {
    "events": ["season", "round"],
    "sessions": ["season", "round", "session_type"],
    "circuits": ["circuit_id"],
    "drivers": ["driver_id"],
    "constructors": ["constructor_id"],
    "entries": ["season", "round", "driver_id"],
    "race_results": ["season", "round", "driver_id"],
    "sprint_results": ["season", "round", "driver_id"],
    "qualifying_results": ["season", "round", "driver_id"],
    "fastf1_sessions": ["season", "round", "session_name"],
    "fastf1_drivers": ["season", "round", "session", "number"],
    "track_status": ["season", "round", "session", "time_s"],
}


def seasons_in_cache(paths: DataPaths) -> list[int]:
    if not paths.jolpica.exists():
        return []
    return sorted(int(p.name) for p in paths.jolpica.iterdir() if p.is_dir() and p.name.isdigit())


def _season_tables(season: int, paths: DataPaths, statuses: StatusMap) -> dict[str, pd.DataFrame]:
    raw = paths.jolpica

    def load(resource: str) -> dict:
        record = jolpica.load_raw(raw, season, resource)
        return record or {"pages": []}

    schedule = load("schedule")
    out = {
        "events": tables.events(season, schedule),
        "sessions": tables.sessions(season, schedule),
        "circuits": tables.circuits(load("circuits")),
        "drivers": tables.drivers(load("drivers")),
        "constructors": tables.constructors(load("constructors")),
        "race_results": tables.race_results(season, load("results"), statuses),
        "sprint_results": tables.sprint_results(season, load("sprint"), statuses),
        "qualifying_results": tables.qualifying_results(season, load("qualifying")),
    }
    out["entries"] = tables.entries(
        out["race_results"], out["qualifying_results"], out["sprint_results"]
    )

    ff1_dir = paths.fastf1 / str(season)
    ff1_schedule = fastf1_client.load_raw(ff1_dir / "schedule.json")
    out["fastf1_sessions"] = (
        tables.fastf1_sessions(season, ff1_schedule) if ff1_schedule else pd.DataFrame()
    )
    drivers, status = [], []
    for path in sorted(ff1_dir.glob("*_[RS].json")) if ff1_dir.exists() else []:
        record = fastf1_client.load_raw(path)
        drivers.append(tables.fastf1_drivers(record))
        status.append(tables.track_status(record))
    out["fastf1_drivers"] = _concat(drivers)
    out["track_status"] = _concat(status)
    return out


def _concat(frames: list[pd.DataFrame]) -> pd.DataFrame:
    frames = [f for f in frames if not f.empty]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def apply_corrections(
    tables_: dict[str, pd.DataFrame], config_dir: Path | None = None
) -> list[str]:
    """Apply config/corrections.yaml to the tables in place. Returns what changed."""
    try:
        corrections = load_yaml("corrections.yaml", config_dir)
    except ConfigError:
        return []
    applied = []
    sessions = tables_["sessions"]
    for fix in corrections.get("session_times") or []:
        if sessions.empty:
            break
        mask = (
            (sessions["season"] == fix["season"])
            & (sessions["round"] == fix["round"])
            & (sessions["session_type"] == fix["session_type"])
        )
        if mask.any():
            sessions.loc[mask, "start_utc"] = pd.Timestamp(fix["start_utc"])
            applied.append(f"{fix['season']} R{fix['round']} {fix['session_type']} start time")
    return applied


def build_processed(
    paths: DataPaths,
    seasons: list[int] | None = None,
    config_dir: Path | None = None,
    write: bool = True,
) -> dict[str, pd.DataFrame]:
    statuses = StatusMap.load(config_dir)
    seasons = seasons or seasons_in_cache(paths)
    per_table: dict[str, list[pd.DataFrame]] = {name: [] for name in TABLE_KEYS}
    for season in seasons:
        for name, df in _season_tables(season, paths, statuses).items():
            per_table[name].append(df)

    result = {}
    for name, frames in per_table.items():
        df = _concat(frames)
        if not df.empty:
            # reference tables repeat across seasons; keep the latest version
            df = df.drop_duplicates(TABLE_KEYS[name], keep="last")
            df = df.sort_values(TABLE_KEYS[name], ignore_index=True)
        result[name] = df

    apply_corrections(result, config_dir)

    if write:
        paths.processed.mkdir(parents=True, exist_ok=True)
        for name, df in result.items():
            df.to_parquet(paths.processed / f"{name}.parquet", index=False)
    return result


def load_processed(paths: DataPaths) -> dict[str, pd.DataFrame]:
    out = {}
    for name in TABLE_KEYS:
        path = paths.processed / f"{name}.parquet"
        out[name] = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    return out


def _sql_ready(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in df.columns:
        if isinstance(df[col].dtype, pd.DatetimeTZDtype):
            df[col] = df[col].map(lambda t: t.isoformat() if pd.notna(t) else None)
    return df


def build_db(paths: DataPaths, processed: dict[str, pd.DataFrame] | None = None) -> Path:
    """Write every processed table into a fresh SQLite database."""
    processed = processed if processed is not None else load_processed(paths)
    db_path = paths.database
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".db.tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    try:
        for name, df in processed.items():
            if df.empty:
                continue
            _sql_ready(df).to_sql(name, conn, index=False)
            keys = TABLE_KEYS[name]
            conn.execute(f"CREATE INDEX idx_{name} ON {name} ({', '.join(keys)})")
        conn.commit()
    finally:
        conn.close()
    tmp.replace(db_path)
    return db_path
