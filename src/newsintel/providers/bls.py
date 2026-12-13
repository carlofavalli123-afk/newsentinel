"""US Bureau of Labor Statistics Public Data API v2.

Limits (https://www.bls.gov/developers/api_faqs.htm): with a free key, 500 queries/day,
50 series per query, 20 years per query; without a key, 25 queries/day, 25 series and
10 years per query.
"""

from __future__ import annotations

from dataclasses import dataclass

from newsintel.providers.base import (
    HttpClient,
    ProviderDataError,
    ProviderUnavailable,
    RateLimit,
    parse_float,
)

API = "https://api.bls.gov/publicAPI/v2/timeseries/data/"


@dataclass(frozen=True)
class BlsObservation:
    series_id: str
    period: str            # YYYY-MM for monthly data
    value: float | None
    preliminary: bool


def make_http(transport=None, sleep=None) -> HttpClient:
    kwargs = {"transport": transport}
    if sleep is not None:
        kwargs["sleep"] = sleep
    return HttpClient("bls", rate_limit=RateLimit(0.25), **kwargs)


class BlsClient:
    def __init__(self, api_key: str | None, http: HttpClient) -> None:
        self.api_key = api_key
        self.http = http

    @property
    def max_series(self) -> int:
        return 50 if self.api_key else 25

    @property
    def max_years(self) -> int:
        return 20 if self.api_key else 10

    def fetch(self, series_ids: list[str], start_year: int, end_year: int) -> list[BlsObservation]:
        if end_year < start_year:
            raise ValueError("end_year before start_year")
        out: list[BlsObservation] = []
        for i in range(0, len(series_ids), self.max_series):
            chunk = series_ids[i : i + self.max_series]
            year = start_year
            while year <= end_year:
                last = min(end_year, year + self.max_years - 1)
                out.extend(self._query(chunk, year, last))
                year = last + 1
        return out

    def _query(self, series: list[str], start_year: int, end_year: int) -> list[BlsObservation]:
        payload = {"seriesid": series, "startyear": str(start_year), "endyear": str(end_year)}
        if self.api_key:
            payload["registrationkey"] = self.api_key
        response = self.http.post_json(API, payload)
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderDataError("bls: invalid JSON") from exc
        status = data.get("status") if isinstance(data, dict) else None
        if status != "REQUEST_SUCCEEDED":
            messages = data.get("message") if isinstance(data, dict) else None
            raise ProviderUnavailable(f"bls: {status or 'no status'} {messages or ''}".strip())
        try:
            series_list = data["Results"]["series"]
        except (KeyError, TypeError) as exc:
            raise ProviderDataError("bls: Results.series missing") from exc
        out = []
        for s in series_list:
            sid = s.get("seriesID")
            for row in s.get("data") or []:
                period = row.get("period", "")
                if not (period.startswith("M") and period[1:].isdigit()) or period == "M13":
                    continue  # skip annual averages and non-monthly periods
                codes = {f.get("code") for f in row.get("footnotes") or [] if isinstance(f, dict)}
                out.append(
                    BlsObservation(
                        series_id=sid,
                        period=f"{int(row['year']):04d}-{int(period[1:]):02d}",
                        value=parse_float(row.get("value")),
                        preliminary="P" in codes,
                    )
                )
        return out
