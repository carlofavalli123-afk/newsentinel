# Testing

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

- Unit tests use small, clearly labelled synthetic records. Synthetic data never enters a real database.
- CI runs on Windows and Linux for every pull request.
- From Phase 2, live smoke tests fetch a small amount of real data from each provider in GitHub Actions.

## Live data checks

`tests/live` downloads small real samples from every source. They run only when
`NEWSINTEL_LIVE_TESTS=1`:

```bash
NEWSINTEL_LIVE_TESTS=1 pytest tests/live -v -rs
```

In CI they run in the `live-data` job, which does not block merges when a third-party
source is down. Keyed providers read `NEWSINTEL_FRED_API_KEY`, `NEWSINTEL_BLS_API_KEY` and
`NEWSINTEL_BEA_API_KEY` from repository secrets and are skipped, with the reason, when a
key is missing.

## Desktop interface tests

`tests/test_ui.py` opens every section, the loading screen and a full start-up and
shutdown cycle on an offscreen display, with synthetic data and fake synchronisation
units (no network). On Linux set `QT_QPA_PLATFORM=offscreen` and install the Qt system
libraries (`libegl1 libxkbcommon0 libgl1 libfontconfig1 libdbus-1-3`); on Windows they
run as is. The tests are skipped when PySide6 cannot be loaded.
