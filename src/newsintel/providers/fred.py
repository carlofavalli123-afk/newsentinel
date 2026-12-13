"""FRED and ALFRED (Federal Reserve Bank of St. Louis).

FRED serves current values; ALFRED (the same API with real-time parameters) serves every
vintage, which is what makes point-in-time history possible: the value as first
published, and the "previous" value as it was known on any past date.

Docs: https://fred.stlouisfed.org/docs/api/fred/
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date

from newsintel.providers.base import (
    HttpClient,
    ProviderDataError,
    ProviderUnavailable,
    RateLimit,
    parse_float,
)

API = "https://api.stlouisfed.org/fred"
GRAPH_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
ALL_TIME_START = "1776-07-04"
ALL_TIME_END = "9999-12-31"
PAGE_LIMIT = 100000


@dataclass(frozen=True)
class Observation:
    date: str          # observation period, YYYY-MM-DD
    value: float | None


@dataclass(frozen=True)
class VintageObservation:
    date: str
    value: float | None
    realtime_start: str  # first day this value was the published value
    realtime_end: str


@dataclass(frozen=True)
class ReleaseDate:
    release_id: int
    date: str


def make_http(transport=None, sleep=None) -> HttpClient:
    kwargs = {"transport": transport}
    if sleep is not None:
        kwargs["sleep"] = sleep
    # 120 requests/min allowed; stay well below it.
    return HttpClient("fred", rate_limit=RateLimit(0.6), **kwargs)


class FredClient:
    def __init__(self, api_key: str | None, http: HttpClient) -> None:
        self.api_key = api_key
        self.http = http

    # ------------------------------------------------------------------ keyed API
    def _get(self, path: str, **params) -> dict:
        if not self.api_key:
            raise ProviderUnavailable(
                "fred: no API key configured (free key, see CONFIGURATION.md)"
            )
        params.update(api_key=self.api_key, file_type="json")
        response = self.http.get(f"{API}/{path}", params=params)
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderDataError(f"fred: invalid JSON from {path}") from exc
        if not isinstance(data, dict):
            raise ProviderDataError(f"fred: unexpected payload from {path}")
        if "error_message" in data:
            raise ProviderUnavailable(f"fred: {data['error_message']}")
        return data

    def observations(self, series_id: str, start: date | None = None) -> list[Observation]:
        params = {"series_id": series_id}
        if start:
            params["observation_start"] = start.isoformat()
        rows = self._paged("series/observations", "observations", **params)
        return [Observation(_req(r, "date"), parse_float(r.get("value"))) for r in rows]

    def vintages(self, series_id: str, start: date | None = None) -> list[VintageObservation]:
        """Every published value of every observation (ALFRED)."""
        params = {
            "series_id": series_id,
            "realtime_start": ALL_TIME_START,
            "realtime_end": ALL_TIME_END,
        }
        if start:
            params["observation_start"] = start.isoformat()
        rows = self._paged("series/observations", "observations", **params)
        return [
            VintageObservation(
                _req(r, "date"), parse_float(r.get("value")),
                _req(r, "realtime_start"), _req(r, "realtime_end"),
            )
            for r in rows
        ]

    def series_release_id(self, series_id: str) -> int:
        data = self._get("series/release", series_id=series_id)
        releases = data.get("releases") or []
        if not releases or "id" not in releases[0]:
            raise ProviderDataError(f"fred: no release found for {series_id}")
        return int(releases[0]["id"])

    def release_dates(self, release_id: int, start: date | None = None) -> list[ReleaseDate]:
        """Release dates including scheduled future ones."""
        params = {
            "release_id": release_id,
            "include_release_dates_with_no_data": "true",
            "realtime_start": ALL_TIME_START,
            "realtime_end": ALL_TIME_END,
            "sort_order": "asc",
        }
        rows = self._paged("release/dates", "release_dates", **params)
        out = [ReleaseDate(int(r.get("release_id", release_id)), _req(r, "date")) for r in rows]
        if start:
            out = [r for r in out if r.date >= start.isoformat()]
        return out

    def _paged(self, path: str, key: str, **params) -> list[dict]:
        rows: list[dict] = []
        offset = 0
        while True:
            data = self._get(path, limit=PAGE_LIMIT, offset=offset, **params)
            page = data.get(key)
            if not isinstance(page, list):
                raise ProviderDataError(f"fred: '{key}' missing from {path}")
            rows.extend(page)
            total = int(data.get("count", len(rows)))
            offset += len(page)
            if not page or offset >= total:
                return rows

    # ------------------------------------------------------------------ keyless CSV
    def graph_csv(self, series_id: str) -> list[Observation]:
        """Public CSV download that needs no key. Used for daily yields as a fallback."""
        response = self.http.get(GRAPH_CSV, params={"id": series_id})
        reader = csv.reader(io.StringIO(response.text))
        header = next(reader, None)
        if not header or len(header) < 2 or header[1].strip() != series_id:
            raise ProviderDataError(f"fred: unexpected CSV header for {series_id}: {header}")
        out = []
        for row in reader:
            if len(row) < 2:
                continue
            out.append(Observation(row[0].strip(), parse_float(row[1])))
        return out


def first_releases(vintages: list[VintageObservation]) -> dict[str, VintageObservation]:
    """The first published value for each observation date (point-in-time 'actual')."""
    first: dict[str, VintageObservation] = {}
    for v in vintages:
        if v.value is None:
            continue
        current = first.get(v.date)
        if current is None or v.realtime_start < current.realtime_start:
            first[v.date] = v
    return first


def value_as_of(vintages: list[VintageObservation], obs_date: str, as_of: str) -> float | None:
    """The value of ``obs_date`` that was published on ``as_of`` (None if not yet out)."""
    for v in vintages:
        if v.date == obs_date and v.realtime_start <= as_of <= v.realtime_end:
            return v.value
    return None


def _req(row: dict, key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        raise ProviderDataError(f"fred: field '{key}' missing")
    return value
