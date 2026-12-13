"""Display formatting. Missing values are shown as a dash, never as zero."""

from __future__ import annotations

from newsintel.timeutil import is_utc_iso, parse_utc_iso

DASH = "—"


def local_dt(iso: str | None, with_date: bool = True) -> str:
    if not iso or not is_utc_iso(iso):
        return DASH
    dt = parse_utc_iso(iso).astimezone()
    return dt.strftime("%d %b %Y %H:%M" if with_date else "%H:%M")


def local_date(iso: str | None) -> str:
    if not iso or not is_utc_iso(iso):
        return DASH
    return parse_utc_iso(iso).astimezone().strftime("%a %d %b %Y")


def num(value, digits: int = 2, suffix: str = "") -> str:
    if value is None:
        return DASH
    try:
        return f"{float(value):,.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return DASH


def signed(value, digits: int = 2, suffix: str = "") -> str:
    if value is None:
        return DASH
    return f"{float(value):+,.{digits}f}{suffix}"


def pct(value, digits: int = 0) -> str:
    """A fraction (0.62) as a percentage (62%)."""
    if value is None:
        return DASH
    return f"{float(value) * 100:.{digits}f}%"


def horizon(minutes: int) -> str:
    return f"{minutes}m" if minutes < 60 else f"{minutes // 60}h"


def plain(value) -> str:
    if value is None:
        return DASH
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)
