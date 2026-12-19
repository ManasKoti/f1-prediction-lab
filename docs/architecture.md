# Architecture

The system is one pipeline with two loops.

The pre-race loop turns data into a locked forecast:

1. **ingest** fetches results, grids and session data, and caches every raw response.
2. **store** cleans the responses into tables and loads them into SQLite. The database is rebuilt from files and is never the source of truth.
3. **validate** checks the tables. A forecast is never built on data that failed a check.
4. **timeline** stamps every fact with the time it became public and serves only facts known before a given as-of time. All feature code reads data through it.
5. **features** builds one row per driver for a checkpoint (A, S or B).
6. **models** turn the feature table into an expected pace and a spread for each driver.
7. **simulate** runs the race 10,000 times and counts win, podium, points and position probabilities.
8. **forecast** writes the forecast, its exact inputs and a manifest with hashes to `archive/`, then it is committed and tagged.

The post-race loop learns from the result:

1. **evaluate** scores every locked forecast against the official result, provisionally after about 3 hours and finally after about 48.
2. **ratings** updates driver and constructor ratings from the final result.
3. **lifecycle** retrains challenger models every four rounds, replays them against the champion on the same past races, and proposes a promotion only if the difference is clear.

**backtest** replays past seasons through the same code path as live forecasts. **site** builds the public website from the archive.

## Rules that the code enforces

- Nothing in `archive/` is modified once committed. A CI check fails on any edit or deletion there.
- Feature code never queries tables directly; it goes through the as-of gate.
- Every forecast records the code commit, model version, random seed and input hash needed to reproduce it.
- All times are stored in UTC.

## Configuration

| File | Contents |
| --- | --- |
| `config/seasons.yaml` | Regulation eras and points systems per season |
| `config/checkpoints.yaml` | When each checkpoint may run, relative to session times |
| `config/models.yaml` | Champion, ghost, challengers and baselines |
| `config/status_map.yaml` | Finishing status text to category (finished, mechanical, incident, ...) |
| `config/constructor_lineage.yaml` | Team IDs that are the same team under different names |
| `config/corrections.yaml` | Fixes for wrong values in the source data, each with its evidence |
| `config/known_issues.yaml` | Validation warnings that have been checked and accepted |

## Data sources

| Data | Source | Cross-checked against |
| --- | --- | --- |
| Results, grid, status, points, qualifying | Jolpica | timing archive driver list (car number and code) |
| Session start times | Jolpica schedule | timing archive schedule (within 10 minutes) |
| Track status (safety car, VSC, red flag) | timing archive | none yet |

The timing archive needs an F1 TV account, so it is optional: `f1lab ingest --timing` fetches it, and the cross-checks run only when its data is present.

FastF1 fills parts of its own results from Jolpica, so comparing finishing orders between the two would not be an independent check. The comparison is limited to data that comes from the timing archive itself.

Tables are described in [data-dictionary.md](data-dictionary.md).
