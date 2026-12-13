# Changelog

All notable changes are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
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
