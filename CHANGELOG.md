# Changelog

All notable changes are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Project structure, packaging configuration and CI on Windows and Linux.
- SQLite schema v1 with numbered migrations and checksum protection.
- Immutable predictions: insert-only tables, SHA-256 content hash, verification at startup.
- Database guards: no prediction before release time, no consensus captured after release,
  no evaluation before its horizon closes, no deletion of historical records,
  missing values stored as NULL with a reason.
- Verified backups with rotation, restore, integrity checks, CSV and JSON export.
- Local settings with free API keys kept outside the repository.
