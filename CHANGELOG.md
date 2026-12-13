# Changelog

All notable changes are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-13

First stable release for Windows 10 and 11 (64-bit).

### Added
- Windows build: PyInstaller one-folder application `NEWSINTEL.exe`, built and self-tested
  in GitHub Actions (`--self-test` starts every section offline), published as
  `NEWSINTEL-windows-x64.zip` with `SHA256SUMS.txt` on GitHub Releases.
- docs/THIRD_PARTY_LICENSES.md.
- GitHub Pages landing page (`site/`): Windows availability and download, clear notice
  that macOS is not available, installation steps, features, principles, changelog and
  release feed; responsive, no external fonts or trackers. Deployed by the Website
  workflow.
- PySide6 desktop interface with a dark theme and eleven sections: Dashboard, Economic
  Calendar, AI Predictions, Market Context, Historical News (with correlations),
  Backtesting, Model Performance (with leaderboard), Prediction History, Self-Learning
  Monitor, Notifications and Settings. Long work runs off the interface thread.
- Startup loading screen with a real progress bar (completed steps over planned steps),
  current operation, completed and failed operations, missing-data notes and the last
  successful synchronisation, in Italian.
- In-app refresh while open (default every 15 minutes) and desktop notifications 30, 15
  and 5 minutes before releases, for new or changed predictions, new data, evaluations,
  new models, significant performance changes and failed updates.
- Settings: free API keys stored locally, notification and refresh options, backups,
  restore on next start, integrity check, CSV/JSON export and data-source status.
- Closing the window stops timers, cancels background work at a safe point and exits;
  a lock prevents two copies from running at once.
- Contrarian detector (theory against history, priced-in runs, dollar/yield/trend/RSI
  confirmation) that draws a conclusion only with significant historical evidence plus a
  second supporting signal; stored with every prediction.
- News correlation engine: macro relationships, event combinations (aligned against
  conflicting releases) and gold/dollar and gold/yield correlations, labelled as
  association, not causation.
- Prediction leaderboard by event type, category, horizon and model, with date and event
  filters; groups under 30 forecasts are never ranked.
- Self-learning: predictions are evaluated after their horizon closes (never modified),
  live performance reports by horizon, event type, model version, volatility regime and
  month, with append-only snapshots for the trend over time.
- Retraining assessment (weekly or after 25 new events): versioned datasets, candidate
  models replayed walk-forward, promotion only on a significant out-of-sample log-loss
  improvement (paired t > 2, at least 200 events), full training-run records and rollback.
- Startup steps "Valutando le previsioni precedenti...", "Aggiornando le statistiche dei
  modelli..." and "Verificando le prestazioni predittive...".
- ML reaction model (regularised multinomial logistic regression on pre-release features
  only) and a hybrid model blending it with the statistical model.
- Confidence score (0-100) with a documented methodology, separate from probabilities.
- Pre-release prediction engine for the next 7 days: six horizons, INSUFFICIENT DATA when
  evidence is thin, expected move/range/spike/reversal, reasons and invalidation factors,
  immutable storage, new versions only on material change.
- Model registry with a statistical baseline (`stat-v1`), promotion and rollback.
- docs/METHODOLOGY.md.
- Event reaction measurement (method r1): XAUUSD move, range and direction 5 minutes to
  4 hours after each release, with a volatility-scaled neutral band; missing prices are
  recorded as missing.
- Reaction dataset with point-in-time consensus, surprise and regimes (gold trend, dollar
  trend, inflation level, rate level, Fed easing/tightening).
- Statistical model with shrinkage towards base rates and sample-size gates
  (INSUFFICIENT DATA below 8 events, "not reliable" below 30), volatility statistics
  (expected move, spike, reversal and continuation probabilities).
- Forecast metrics: accuracy, directional accuracy, precision/recall/F1, Brier score, log
  loss and calibration, each with its sample size.
- Walk-forward backtester that only trains on reactions fully observed before each event.
- Market context as of any moment, using only bars closed by then: price and data lag,
  1h/4h/1d/5d changes, ATR, RSI, EMAs and SMAs, trend, 1h market structure, support and
  resistance from swing clusters, realised volatility and regime, recent highs/lows, dollar
  index proxy, 2Y/10Y yields (used only after their publication) and cross-asset
  correlations. Missing inputs are listed as limitations, never filled.
- Event catalogue of 29 US event types (inflation, employment, growth, Fed, Treasury).
- Point-in-time history from ALFRED vintages: actual as first published, previous as known
  the day before, every later revision as a separate row.
- Historical import from 1 Dec 2017 (labelled `extended` before 2025) and incremental,
  resumable sync with real progress: FRED economic series, FOMC decisions, Treasury
  auctions, Fed speeches and minutes, weekly consensus capture, daily 2Y/10Y yields and
  Dukascopy 1-minute bars for XAUUSD, the dollar index CFD and IEF.
- `newsintel sync` command.
- Data providers: FRED/ALFRED (with vintages and release dates), BLS, BEA, US Treasury
  auctions and par yields, Federal Reserve RSS feeds, the weekly calendar export, and
  Dukascopy 1-minute candles. Shared HTTPS client with retries, rate limits and response
  validation; missing values stay missing.
- Live data checks in CI (`tests/live`), non-blocking, using repository secrets for keys.
- Project structure, packaging configuration and CI on Windows and Linux.
- SQLite schema v1 with numbered migrations and checksum protection.
- Immutable predictions: insert-only tables, SHA-256 content hash, verification at startup.
- Database guards: no prediction before release time, no consensus captured after release,
  no evaluation before its horizon closes, no deletion of historical records,
  missing values stored as NULL with a reason.
- Verified backups with rotation, restore, integrity checks, CSV and JSON export.
- Local settings with free API keys kept outside the repository.
