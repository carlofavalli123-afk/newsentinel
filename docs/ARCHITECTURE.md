# Architecture

NEWSINTEL is one PySide6 desktop process. Network, analysis and training run on worker threads owned by that process; closing the main window cancels them and the process exits. Nothing is installed as a service or scheduled task.

## Packages (`src/newsintel/`)

| Package | Responsibility | Phase |
| --- | --- | --- |
| `config` | Settings, local paths, free API keys outside the repository | 1 |
| `db` | SQLite schema, migrations, integrity, backups, exports, immutable predictions | 1 |
| `providers` | One module per data source, with rate limits, retries and response validation | 2 |
| `calendar` | Event catalogue, schedules, UTC normalisation, preliminary/revised/final values | 3 |
| `sync` | Startup and in-app refresh pipeline with real progress and resumable checkpoints | 3, 9 |
| `market` | Bars, ATR, RSI, moving averages, levels, structure, cross-asset correlations | 4 |
| `stats` | Event reaction statistics, volatility, sample-size gates | 5 |
| `backtest` | Walk-forward evaluation and performance metrics | 5 |
| `ml` | Point-in-time features, time-ordered training, hybrid blending (calibration is measured, see METHODOLOGY) | 6 |
| `predict` | Pre-release predictions for 5m to 4h, confidence score, explanations | 6 |
| `learning` | Evaluation, performance review, retraining assessment, promotion, rollback | 7 |
| `intel` | Contrarian detector, correlation engine, leaderboard | 8 |
| `notify` | Notification rules (alerts, predictions, data, evaluations, models, failures), only while open. No Telegram integration in 1.0 | 9 |
| `ui` | Loading screen, the 11 sections, background jobs, tray notifications, clean shutdown | 9 |

Packaging lives in `packaging/` (PyInstaller one-folder build with a `--self-test` check) and
the website in `site/` (GitHub Pages).

## Data integrity rules enforced by the database

- `predictions` and `prediction_horizons` reject UPDATE and DELETE. Each prediction stores a SHA-256 hash of its canonical content; `newsintel check` and every startup recompute it.
- A prediction must be generated before its event's scheduled UTC time, and its data cutoff cannot be after its generation time.
- Horizon probabilities must each lie in [0, 1] and total 1. A horizon with too little evidence is stored as `insufficient_data`, with no probabilities and a reason.
- `evaluations` are insert-only and can only be written once the horizon has closed.
- `event_observations` and `consensus_snapshots` are append-only. A revision is a new row with a later vintage. A consensus captured at or after release time is rejected.
- Missing values are NULL with `value_status = 'missing'` and a reason; 0 is never used for "unknown".
- Historical tables reject DELETE.
- Every price bar belongs to one provider instrument, so feeds are never mixed.

## Timestamps

Stored as `YYYY-MM-DDTHH:MM:SSZ` UTC strings; naive datetimes are rejected. The UI converts to the user's local time zone.

## History tiers

- `core`: events from 1 January 2025, the official coverage start.
- `extended`: events from 1 December 2017 to 31 December 2024, imported to enlarge samples for reaction and volatility statistics. These events have no point-in-time consensus and are labelled everywhere they are used.
