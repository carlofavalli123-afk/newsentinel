"""Application settings and local paths.

API keys are never stored in the repository. They are read, in order of priority, from
environment variables and then from a local ``settings.toml`` file in the user's
NEWSINTEL configuration folder (on Windows: ``%LOCALAPPDATA%\\NEWSINTEL``).
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from platformdirs import user_data_dir

from newsintel import APP_NAME

#: Free API keys NEWSINTEL can use. Each maps to the environment variable that overrides it.
API_KEY_ENV_VARS: dict[str, str] = {
    "fred": "NEWSINTEL_FRED_API_KEY",
    "bls": "NEWSINTEL_BLS_API_KEY",
    "bea": "NEWSINTEL_BEA_API_KEY",
}

SETTINGS_FILE_NAME = "settings.toml"
DATABASE_FILE_NAME = "newsintel.sqlite3"


def default_data_dir() -> Path:
    """Folder holding the database, backups, logs and local settings."""
    override = os.environ.get("NEWSINTEL_DATA_DIR")
    if override:
        return Path(override)
    return Path(user_data_dir(APP_NAME, appauthor=False))


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    api_keys: dict[str, str] = field(default_factory=dict)
    backup_keep: int = 10

    @property
    def database_path(self) -> Path:
        return self.data_dir / DATABASE_FILE_NAME

    @property
    def backup_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def export_dir(self) -> Path:
        return self.data_dir / "exports"

    def api_key(self, provider: str) -> str | None:
        """Return the configured key for ``provider``, or ``None`` when it is not set."""
        return self.api_keys.get(provider) or None

    def __repr__(self) -> str:  # never print keys in logs or tracebacks
        configured = sorted(k for k, v in self.api_keys.items() if v)
        return (
            f"Settings(data_dir={str(self.data_dir)!r}, "
            f"api_keys_configured={configured}, backup_keep={self.backup_keep})"
        )


def load_settings(data_dir: Path | None = None) -> Settings:
    """Load settings from the local settings file and environment variables."""
    data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
    file_values: dict = {}
    settings_path = data_dir / SETTINGS_FILE_NAME
    if settings_path.is_file():
        with settings_path.open("rb") as fh:
            file_values = tomllib.load(fh)

    file_keys = file_values.get("api_keys", {}) or {}
    api_keys: dict[str, str] = {}
    for provider, env_var in API_KEY_ENV_VARS.items():
        value = os.environ.get(env_var) or file_keys.get(provider) or ""
        value = str(value).strip()
        if value:
            api_keys[provider] = value

    backup_keep = int(file_values.get("backup", {}).get("keep", 10))
    if backup_keep < 1:
        raise ValueError("backup.keep must be at least 1")

    return Settings(data_dir=data_dir, api_keys=api_keys, backup_keep=backup_keep)


def ensure_dirs(settings: Settings) -> None:
    for path in (settings.data_dir, settings.backup_dir, settings.log_dir, settings.export_dir):
        path.mkdir(parents=True, exist_ok=True)
