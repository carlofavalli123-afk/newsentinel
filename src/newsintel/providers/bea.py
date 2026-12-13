"""US Bureau of Economic Analysis API (NIPA tables: PCE, GDP).

Requires a free UserID. Values arrive as text with thousands separators.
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

API = "https://apps.bea.gov/api/data"


@dataclass(frozen=True)
class BeaValue:
    table: str
    line: int
    series_code: str
    period: str          # e.g. 2025M01 or 2025Q1
    value: float | None


def make_http(transport=None, sleep=None) -> HttpClient:
    kwargs = {"transport": transport}
    if sleep is not None:
        kwargs["sleep"] = sleep
    return HttpClient("bea", rate_limit=RateLimit(1.0), **kwargs)


class BeaClient:
    def __init__(self, api_key: str | None, http: HttpClient) -> None:
        self.api_key = api_key
        self.http = http

    def nipa(self, table: str, frequency: str, years: list[int]) -> list[BeaValue]:
        if not self.api_key:
            raise ProviderUnavailable("bea: no API key configured (free key, see CONFIGURATION.md)")
        params = {
            "UserID": self.api_key,
            "method": "GetData",
            "DataSetName": "NIPA",
            "TableName": table,
            "Frequency": frequency,
            "Year": ",".join(str(y) for y in years),
            "ResultFormat": "JSON",
        }
        response = self.http.get(API, params=params)
        try:
            root = response.json()["BEAAPI"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderDataError("bea: BEAAPI root missing") from exc
        results = root.get("Results") or {}
        if isinstance(results, list):
            results = results[0] if results else {}
        error = root.get("Error") or results.get("Error")
        if error:
            detail = error.get("APIErrorDescription") if isinstance(error, dict) else error
            raise ProviderUnavailable(f"bea: {detail}")
        rows = results.get("Data")
        if not isinstance(rows, list):
            raise ProviderDataError("bea: Results.Data missing")
        return [
            BeaValue(
                table=table,
                line=int(r["LineNumber"]),
                series_code=str(r.get("SeriesCode", "")),
                period=str(r["TimePeriod"]),
                value=parse_float(r.get("DataValue")),
            )
            for r in rows
        ]
