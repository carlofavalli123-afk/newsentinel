# NEWSINTEL

AI-powered economic news intelligence for **XAUUSD** (gold vs US dollar), as a Windows desktop application.

NEWSINTEL analyses scheduled US macroeconomic events, forecasts how XAUUSD may react before each release, then checks its own forecasts against what the market actually did. It is built to show its real track record, including when the evidence is too thin to forecast at all.

> **Analysis only.** NEWSINTEL never opens, closes or modifies trades and has no broker connection.
> **Runs only while open.** No background services, scheduled tasks or processes after you exit.
> **€0 to run.** Only free, public data sources and open-source libraries.

## Status

Under active development, one phase per pull request. See [CHANGELOG.md](CHANGELOG.md).

| Phase | Scope | State |
| --- | --- | --- |
| 1-3 | Foundation, data providers, historical import and incremental sync | Done |
| 4-8 | Market context, statistics, ML, predictions, self-learning, advanced intelligence | Done |
| 9 | Desktop interface, loading screen, notifications | Done |
| 10-11 | Website, Windows executable and release | Planned |

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Data sources](docs/DATA_SOURCES.md) and [data limitations](docs/DATA_LIMITATIONS.md)
- [Configuration and free API keys](docs/CONFIGURATION.md)
- [Model methodology](docs/METHODOLOGY.md)
- [Testing](docs/TESTING.md)

## Development setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows; use source .venv/bin/activate elsewhere
pip install -e ".[dev]"
pytest
```

Start the desktop application:

```bash
newsintel-app                   # or: python -m newsintel.ui
```

Database tools:

```bash
newsintel init-db     # create or upgrade the local database
newsintel check       # integrity check, including prediction hash verification
newsintel backup      # verified backup with rotation
newsintel sync        # download only missing data from every free source
newsintel export predictions --format csv
```

Windows end users will get a standalone installer from GitHub Releases; Python is only needed for development.
