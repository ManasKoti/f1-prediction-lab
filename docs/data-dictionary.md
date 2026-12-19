# Data dictionary

Processed tables live in `data/processed/` as Parquet files and are loaded into `data/f1lab.db` by `f1lab build-db`. All times are UTC. IDs are Jolpica's text IDs (`max_verstappen`, `mclaren`, `albert_park`).

## Reference tables

| Table | One row per | Columns |
| --- | --- | --- |
| `events` | race weekend | season, round, event_name, circuit_id, race_date, format (`standard` or `sprint`) |
| `sessions` | session | season, round, session_type, start_utc |
| `circuits` | circuit | circuit_id, name, locality, country, lat, lon |
| `drivers` | driver | driver_id, code, permanent_number, given_name, family_name, date_of_birth, nationality |
| `constructors` | team | constructor_id, name, nationality |
| `entries` | driver per round | season, round, driver_id, constructor_id, number |

Session types: `practice_1`, `practice_2`, `practice_3`, `sprint_qualifying` (the 2023 sprint shootout is stored under this type too), `sprint`, `qualifying`, `race`.

## Results

| Table | One row per | Columns |
| --- | --- | --- |
| `race_results` | driver per Grand Prix | season, round, driver_id, constructor_id, number, position, position_text, classified, grid, laps, status, status_category, points, time_ms, fastest_lap_rank |
| `sprint_results` | driver per sprint | same as `race_results` |
| `qualifying_results` | driver per qualifying | season, round, driver_id, constructor_id, number, position, q1_ms, q2_ms, q3_ms |

- `position` is the official order, including non-classified cars at the back. `classified` is false when `position_text` is not a number (R retired, D disqualified, W withdrew, N not classified).
- `grid` is 0 for a pit-lane start.
- `status_category` comes from `config/status_map.yaml`: finished, mechanical, incident, disqualified, did_not_start or other.

## From the F1 timing archive

| Table | One row per | Columns |
| --- | --- | --- |
| `fastf1_sessions` | session | season, round, event_name, event_format, session_name, session_type, start_utc |
| `fastf1_drivers` | driver per race or sprint | season, round, session (`R` or `S`), number, abbreviation, team_name, full_name |
| `track_status` | track status change | season, round, session, time_s, since_start_s, status_code, status, message, lap |

Track status values: `clear`, `yellow`, `safety_car`, `vsc`, `vsc_ending`, `red_flag`. `time_s` is FastF1's session time and `since_start_s` is seconds from the actual session start. `lap` is the leader's lap at the time of the change, 0 before the start.

These tables are used to cross-check Jolpica: session start times must agree within 10 minutes, and every car number must belong to the same driver in both sources.

## Validation

`data_issues.parquet` holds the latest validation run: severity, check, season, round, detail, acknowledged, note, raised_at. Errors stop the database from being built. Warnings are reported and kept.

Two config files deal with problems in the sources:

- `config/corrections.yaml` fixes a wrong value while the tables are built, for example a race start time that is an hour out in Jolpica. Each fix records where the right value comes from.
- `config/known_issues.yaml` lists warnings that are correct as they stand, such as the half points at the 2021 Belgian GP. They are still reported, marked as acknowledged, and don't count as warnings.
