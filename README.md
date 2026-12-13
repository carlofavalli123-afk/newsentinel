# NEWSINTEL

AI-powered economic news intelligence for **XAUUSD** (gold vs US dollar), as a Windows desktop application.

NEWSINTEL analyses scheduled US macroeconomic events, forecasts how XAUUSD may react before each release, then checks its own forecasts against what the market actually did. It is built to show its real track record, including when the evidence is too thin to forecast at all.

> **Analysis only.** NEWSINTEL never opens, closes or modifies trades and has no broker connection.
> **Runs only while open.** No background services, scheduled tasks or processes after you exit.
> **€0 to run.** Only free, public data sources and open-source libraries.

## Download and install (Windows 10/11, 64-bit)

1. Download `NEWSINTEL-windows-x64.zip` from the [latest release](https://github.com/carlofavalli123-afk/newsentinel/releases/latest) and, optionally, check it against `SHA256SUMS.txt`.
2. Extract it anywhere and run `NEWSINTEL.exe`. The build is not code-signed: if SmartScreen asks, choose *More info* → *Run anyway*.
3. In **Settings**, add a free FRED API key ([how](docs/CONFIGURATION.md)) so the economic calendar history can be downloaded.

The first start downloads history from free sources and takes a while; later starts fetch only what is new. Data is kept in `%LOCALAPPDATA%\NEWSINTEL`. macOS is not available in this version. Project page: <https://carlofavalli123-afk.github.io/newsentinel/>.

## What it does

- Economic calendar of US releases that move gold, with previous, forecast (when captured before release) and actual values, preliminary and revised.
- Pre-release LONG/SHORT/NEUTRAL probabilities at 5m, 15m, 30m, 1h, 2h and 4h, or INSUFFICIENT DATA; expected move, range and spike/reversal probabilities; a separate 0-100 confidence score; reasons, invalidation factors and contrarian checks.
- Market context: trend, ATR, RSI, moving averages, support/resistance, structure, dollar index proxy, 2Y/10Y yields, correlations.
- Self-evaluation of every stored prediction, performance reports and a leaderboard, and retraining that promotes a model only on significant out-of-sample improvement, with rollback.

## Status

Version 1.0.0. See [CHANGELOG.md](CHANGELOG.md) and [data limitations](docs/DATA_LIMITATIONS.md) for what free sources cannot provide (notably historical consensus before 2025 and intraday yields).

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Data sources](docs/DATA_SOURCES.md) and [data limitations](docs/DATA_LIMITATIONS.md)
- [Configuration and free API keys](docs/CONFIGURATION.md)
- [Model methodology](docs/METHODOLOGY.md)
- [Testing](docs/TESTING.md)
- [Third-party software and data licences](docs/THIRD_PARTY_LICENSES.md)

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

Build the Windows executable locally with `pip install -e . pyinstaller` and
`powershell -File packaging\build_windows.ps1`; the Windows build workflow does the same on
every version tag and publishes the release.
