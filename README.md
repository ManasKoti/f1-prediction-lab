# F1 Prediction Lab

A season-long, pre-registered Formula 1 forecasting experiment.

Before every Grand Prix of the 2027 season, the system builds a forecast from the data available at that moment and commits it to this repository before the session starts. After the race it scores the forecast against the official result, updates its driver and constructor ratings, and every few rounds tests whether a retrained model is good enough to replace the current one.

The question it answers by the end of the season:

> Can a forecasting system learn from a live F1 season and get measurably better at predicting it, compared with a frozen copy of itself and with simple rules of thumb?

## How it works

Each race weekend has up to three locked forecasts:

| Checkpoint | Locked | Predicts |
| --- | --- | --- |
| A | before Practice 1 | the Grand Prix, from previous rounds only |
| S | after Sprint Qualifying (sprint weekends) | the Sprint |
| B | after the starting grid is published | the Grand Prix, with qualifying and grid |

Every probability (win, podium, points, finishing position) comes from one Monte Carlo race simulation, so the numbers are consistent with each other. Forecasts are scored with the ranked probability score of the full finishing-position distribution, against three baselines and a frozen copy of the round 1 model.

Locked forecasts are never edited. The commit history is the proof that each one existed before its session.

## Status

In development. The 2027 season starts in Bahrain on 14 March.

- [x] Project skeleton, config, CI
- [x] Data ingestion and validation (Jolpica, FastF1)
- [ ] Point-in-time data access
- [ ] Ratings engine and race simulator
- [ ] Features and pace models
- [ ] Historical backtest (2022-2026)
- [ ] Forecast archive and scheduled automation
- [ ] Website

## Setup

Requires Python 3.12 or later.

```powershell
git clone https://github.com/ManasKoti/f1-prediction-lab.git
cd f1-prediction-lab
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
f1lab info
pytest
```

On macOS or Linux, activate with `source .venv/bin/activate`.

## Getting the data

```powershell
f1lab ingest --season 2018-2026
f1lab build-db
```

`ingest` downloads results, qualifying, sprints and the schedule into `data/raw/` and skips anything already there, so it can be stopped and restarted.

Race-session data from the F1 timing archive (car numbers, safety car, VSC and red flag periods) needs an F1 TV account. Add `--timing` to fetch it:

```powershell
f1lab ingest --season 2018-2026 --timing
```

FastF1 signs in with the `F1_USERNAME` and `F1_PASSWORD` environment variables if they are set, otherwise it asks in the terminal, and it reuses the token on later runs.

FastF1 allows 500 requests an hour, which covers roughly three seasons of races. When the limit is reached the run stops and can be started again later, or `--wait` pauses until the limit resets and carries on, so the full history can be left to run unattended:

```powershell
f1lab ingest --season 2018-2026 --timing --wait
```

`build-db` turns the raw files into tables in `data/processed/`, validates them, and writes `data/f1lab.db`. It stops if validation finds errors. See [docs/data-dictionary.md](docs/data-dictionary.md) for the tables.

## Layout

```
config/           seasons, points, checkpoints, models, status map, team lineage
src/f1lab/        the package (see docs/architecture.md)
tests/
docs/
```

## Data

Results, grids and standings come from the [Jolpica F1 API](https://github.com/jolpica/jolpica-f1). Session times, laps and track status come from the F1 timing archive through [FastF1](https://docs.fastf1.dev/).

## License

No license has been chosen yet. All rights reserved.
