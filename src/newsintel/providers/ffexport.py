"""Forex Factory weekly calendar export: current week's schedule with forecast and previous.

Terms: Forex Factory prohibits copying or redistributing its calendar database. NEWSINTEL
reads the public weekly export once per run, keeps the values on the user's own computer
for personal analysis, and never redistributes them.

The forecast captured before the scheduled time is the only point-in-time consensus
NEWSINTEL records.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from newsintel.providers.base import HttpClient, ProviderDataError, RateLimit
from newsintel.timeutil import to_utc_iso

URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
_NUMBER = re.compile(r"^\s*([<>]?)(-?\d+(?:\.\d+)?)\s*([%KMBT]?)\s*$", re.IGNORECASE)
_SCALE = {"": 1.0, "%": 1.0, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}


@dataclass(frozen=True)
class WeeklyEvent:
    title: str
    country: str
    scheduled_utc: str | None   # None for all-day or tentative items
    impact: str
    forecast_text: str | None
    forecast: float | None
    previous_text: str | None
    previous: float | None
    unit: str | None


def make_http(transport=None, sleep=None) -> HttpClient:
    kwargs = {"transport": transport, "retries": 1}
    if sleep is not None:
        kwargs["sleep"] = sleep
    return HttpClient("ffexport", rate_limit=RateLimit(5.0), **kwargs)


def parse_value(text: str | None) -> tuple[float | None, str | None]:
    """'0.3%' -> (0.3, '%'), '256K' -> (256000.0, 'K'); unparseable or empty -> (None, None)."""
    if text is None or not str(text).strip():
        return None, None
    m = _NUMBER.match(str(text))
    if not m:
        return None, None
    unit = m.group(3).upper()
    return float(m.group(2)) * _SCALE[unit], unit or None


def parse_weekly(payload: object) -> list[WeeklyEvent]:
    if not isinstance(payload, list):
        raise ProviderDataError("ffexport: expected a JSON list")
    out = []
    for item in payload:
        if not isinstance(item, dict) or "title" not in item or "date" not in item:
            raise ProviderDataError("ffexport: item without title/date")
        try:
            when = datetime.fromisoformat(item["date"])
        except ValueError as exc:
            raise ProviderDataError(f"ffexport: bad date {item['date']!r}") from exc
        # All-day/tentative items carry midnight local time; NEWSINTEL treats them as unknown.
        scheduled = None if (when.hour, when.minute) == (0, 0) else to_utc_iso(when)
        forecast_text = (item.get("forecast") or "").strip() or None
        previous_text = (item.get("previous") or "").strip() or None
        forecast, unit = parse_value(forecast_text)
        previous, prev_unit = parse_value(previous_text)
        out.append(WeeklyEvent(
            title=str(item["title"]).strip(), country=str(item.get("country", "")).strip(),
            scheduled_utc=scheduled, impact=str(item.get("impact", "")).strip(),
            forecast_text=forecast_text, forecast=forecast,
            previous_text=previous_text, previous=previous, unit=unit or prev_unit,
        ))
    return out


class WeeklyExportClient:
    def __init__(self, http: HttpClient) -> None:
        self.http = http

    def this_week(self, country: str = "USD") -> list[WeeklyEvent]:
        try:
            payload = self.http.get(URL).json()
        except ValueError as exc:
            raise ProviderDataError("ffexport: invalid JSON") from exc
        return [e for e in parse_weekly(payload) if e.country == country]
