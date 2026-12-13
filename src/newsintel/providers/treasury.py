"""US Treasury: auction results and schedule (Fiscal Data API) and daily par yields.

Fiscal Data docs: https://fiscaldata.treasury.gov/api-documentation/
No key is required.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime

from newsintel.providers.base import HttpClient, ProviderDataError, RateLimit, parse_float

FISCAL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
AUCTIONS = f"{FISCAL}/v1/accounting/od/auctions_query"
UPCOMING = f"{FISCAL}/v1/accounting/od/upcoming_auctions"
PAR_YIELD_CSV = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all"
)


@dataclass(frozen=True)
class Auction:
    auction_date: str
    security_type: str
    security_term: str
    cusip: str | None
    announcement_date: str | None
    high_yield: float | None
    bid_to_cover: float | None
    scheduled_only: bool


@dataclass(frozen=True)
class ParYield:
    date: str
    tenor: str      # '2Y' or '10Y'
    value: float | None


def make_http(transport=None, sleep=None) -> HttpClient:
    kwargs = {"transport": transport}
    if sleep is not None:
        kwargs["sleep"] = sleep
    return HttpClient("treasury", rate_limit=RateLimit(0.5), **kwargs)


def _null(value):
    return None if value in (None, "", "null") else value


class TreasuryClient:
    def __init__(self, http: HttpClient) -> None:
        self.http = http

    def _paged(self, url: str, params: dict) -> list[dict]:
        rows: list[dict] = []
        page = 1
        while True:
            q = dict(params, **{"page[number]": page, "page[size]": 1000})
            data = self.http.get(url, params=q).json()
            if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                raise ProviderDataError("treasury: 'data' missing")
            rows.extend(data["data"])
            total_pages = int((data.get("meta") or {}).get("total-pages", page))
            if page >= total_pages:
                return rows
            page += 1

    def auctions(self, since: date) -> list[Auction]:
        rows = self._paged(AUCTIONS, {"filter": f"auction_date:gte:{since.isoformat()}",
                                      "sort": "auction_date"})
        return [self._auction(r, scheduled_only=False) for r in rows]

    def upcoming_auctions(self) -> list[Auction]:
        return [self._auction(r, scheduled_only=True) for r in self._paged(UPCOMING, {})]

    @staticmethod
    def _auction(r: dict, scheduled_only: bool) -> Auction:
        try:
            return Auction(
                auction_date=r["auction_date"],
                security_type=r["security_type"],
                security_term=r["security_term"],
                cusip=_null(r.get("cusip")),
                announcement_date=_null(r.get("announcemt_date")),
                high_yield=parse_float(_null(r.get("high_yield"))),
                bid_to_cover=parse_float(_null(r.get("bid_to_cover_ratio"))),
                scheduled_only=scheduled_only,
            )
        except KeyError as exc:
            raise ProviderDataError(f"treasury: auction field missing: {exc}") from exc

    def par_yields(self, year: int) -> list[ParYield]:
        params = {"type": "daily_treasury_yield_curve", "field_tdr_date_value": str(year),
                  "_format": "csv"}
        text = self.http.get(PAR_YIELD_CSV.format(year=year), params=params).text
        reader = csv.DictReader(io.StringIO(text))
        fields = reader.fieldnames or []
        if "Date" not in fields or "2 Yr" not in fields or "10 Yr" not in fields:
            raise ProviderDataError(f"treasury: unexpected yield CSV header {fields}")
        out = []
        for row in reader:
            day = datetime.strptime(row["Date"].strip(), "%m/%d/%Y").date().isoformat()
            out.append(ParYield(day, "2Y", parse_float(row["2 Yr"])))
            out.append(ParYield(day, "10Y", parse_float(row["10 Yr"])))
        return out
