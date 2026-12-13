# Testing

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

- Unit tests use small, clearly labelled synthetic records. Synthetic data never enters a real database.
- CI runs on Windows and Linux for every pull request.
- From Phase 2, live smoke tests fetch a small amount of real data from each provider in GitHub Actions.
