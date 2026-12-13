"""UTC timestamp helpers. Every stored timestamp uses ``YYYY-MM-DDTHH:MM:SSZ``."""

from __future__ import annotations

import re
from datetime import UTC, datetime

_ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def to_utc_iso(dt: datetime) -> str:
    """Format an aware datetime as a UTC ISO string. Naive datetimes are rejected."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("naive datetime: timezone is required to store a timestamp")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now_iso() -> str:
    return to_utc_iso(utc_now())


def parse_utc_iso(value: str) -> datetime:
    if not _ISO_UTC.match(value):
        raise ValueError(f"not a UTC timestamp in YYYY-MM-DDTHH:MM:SSZ form: {value!r}")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def is_utc_iso(value: str) -> bool:
    return bool(_ISO_UTC.match(value))
