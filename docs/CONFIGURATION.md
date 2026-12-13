# Configuration

NEWSINTEL keeps its database, backups, logs and settings in one folder:

- Windows: `%LOCALAPPDATA%\NEWSINTEL`
- Override for development: set `NEWSINTEL_DATA_DIR`.

## Free API keys

Keys are never stored in the repository. Put them in `settings.toml` in the data folder, or set the environment variables, which take priority.

```toml
[api_keys]
fred = "your-fred-key"
bls  = "your-bls-key"
bea  = "your-bea-key"

[backup]
keep = 10
```

| Provider | Environment variable | How to get a free key |
| --- | --- | --- |
| FRED / ALFRED | `NEWSINTEL_FRED_API_KEY` | Create a free account at fred.stlouisfed.org, then request an API key under My Account. No payment details. |
| BLS | `NEWSINTEL_BLS_API_KEY` | Register with an email address on the BLS API registration page; the key arrives by email and is renewed yearly. |
| BEA | `NEWSINTEL_BEA_API_KEY` | Register with an email address on the BEA API sign-up page. |

Without a key, the matching provider is reported as unavailable and the rest of the app keeps working.
