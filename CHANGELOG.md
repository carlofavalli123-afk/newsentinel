# Changelog

All notable changes are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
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
