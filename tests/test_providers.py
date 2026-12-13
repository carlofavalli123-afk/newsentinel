"""Provider parsing and error handling.

Every payload here is SYNTHETIC: it copies each provider's documented response format
with made-up numbers so the parsers can be tested offline. None of it is real data.
"""

from __future__ import annotations

import json
import lzma
import struct
from datetime import date

import httpx
import pytest

from newsintel.providers import bea, bls, dukascopy, fed, ffexport, fred, treasury
from newsintel.providers.base import (
    HttpClient,
    ProviderDataError,
    ProviderUnavailable,
    RateLimit,
    parse_float,
)


def _http(module, handler):
    return module.make_http(transport=httpx.MockTransport(handler), sleep=lambda s: None)


# ---------------------------------------------------------------- base client
def test_parse_float_never_turns_missing_into_zero():
    assert parse_float(".") is None
    assert parse_float("") is None
    assert parse_float("1,234.5") == 1234.5
    with pytest.raises(ProviderDataError):
        parse_float("abc")


def test_retries_then_succeeds():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503 if len(calls) < 3 else 200, text="ok")

    client = HttpClient("x", transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert client.get("https://example.org/").text == "ok"
    assert len(calls) == 3


def test_gives_up_and_reports_unavailable():
    client = HttpClient("x", retries=2, sleep=lambda s: None,
                        transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(ProviderUnavailable, match="after 3 tries"):
        client.get("https://example.org/")


def test_network_error_is_unavailable():
    def handler(request):
        raise httpx.ConnectError("refused")

    client = HttpClient("x", retries=1, sleep=lambda s: None, transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderUnavailable, match="ConnectError"):
        client.get("https://example.org/")


def test_http_only_rejected():
    client = HttpClient("x", transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    with pytest.raises(ValueError, match="HTTPS"):
        client.get("http://example.org/")


def test_api_key_not_leaked_in_error():
    client = HttpClient("x", transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    with pytest.raises(ProviderUnavailable) as err:
        client.get("https://example.org/data", params={"api_key": "SECRET"})
    assert "SECRET" not in str(err.value)


def test_rate_limit_spaces_requests():
    slept = []
    limit = RateLimit(1.0)
    limit.wait(slept.append)
    limit.wait(slept.append)
    assert slept and slept[0] > 0.9


# ---------------------------------------------------------------- FRED / ALFRED
def test_fred_requires_key():
    client = fred.FredClient(None, _http(fred, lambda r: httpx.Response(200, json={})))
    with pytest.raises(ProviderUnavailable, match="no API key"):
        client.observations("CPIAUCSL")


def test_fred_vintages_and_point_in_time():
    payload = {"count": 3, "observations": [
        {"realtime_start": "2025-02-12", "realtime_end": "2025-03-11", "date": "2025-01-01", "value": "100.0"},
        {"realtime_start": "2025-03-12", "realtime_end": "9999-12-31", "date": "2025-01-01", "value": "100.2"},
        {"realtime_start": "2025-03-12", "realtime_end": "9999-12-31", "date": "2025-02-01", "value": "."},
    ]}

    def handler(request):
        assert request.url.params["realtime_start"] == fred.ALL_TIME_START
        assert request.url.params["api_key"] == "k"
        return httpx.Response(200, json=payload)

    client = fred.FredClient("k", _http(fred, handler))
    vintages = client.vintages("SYNTHETIC")
    first = fred.first_releases(vintages)
    assert first["2025-01-01"].value == 100.0           # value as first published
    assert "2025-02-01" not in first                    # missing stays missing
    assert fred.value_as_of(vintages, "2025-01-01", "2025-03-01") == 100.0
    assert fred.value_as_of(vintages, "2025-01-01", "2025-04-01") == 100.2
    assert fred.value_as_of(vintages, "2025-01-01", "2025-02-01") is None  # not yet released


def test_fred_paginates():
    pages = [
        {"count": 3, "observations": [{"date": "2025-01-01", "value": "1"}, {"date": "2025-02-01", "value": "2"}]},
        {"count": 3, "observations": [{"date": "2025-03-01", "value": "3"}]},
    ]

    def handler(request):
        return httpx.Response(200, json=pages[0] if request.url.params["offset"] == "0" else pages[1])

    obs = fred.FredClient("k", _http(fred, handler)).observations("SYNTHETIC")
    assert [o.value for o in obs] == [1.0, 2.0, 3.0]


def test_fred_error_message_reported():
    client = fred.FredClient("bad", _http(fred, lambda r: httpx.Response(200, json={"error_message": "Bad api_key"})))
    with pytest.raises(ProviderUnavailable, match="Bad api_key"):
        client.observations("X")


def test_fred_graph_csv_keyless():
    csv_text = "observation_date,DGS10\n2025-01-02,4.57\n2025-01-03,\n"
    client = fred.FredClient(None, _http(fred, lambda r: httpx.Response(200, text=csv_text)))
    obs = client.graph_csv("DGS10")
    assert obs[0].value == 4.57 and obs[1].value is None


def test_fred_graph_csv_rejects_wrong_series():
    client = fred.FredClient(None, _http(fred, lambda r: httpx.Response(200, text="DATE,OTHER\n")))
    with pytest.raises(ProviderDataError):
        client.graph_csv("DGS10")


# ---------------------------------------------------------------- BLS
def test_bls_parses_and_flags_preliminary():
    payload = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": "SYN", "data": [
        {"year": "2025", "period": "M02", "value": "101.5", "footnotes": [{"code": "P", "text": "preliminary"}]},
        {"year": "2025", "period": "M01", "value": "101.0", "footnotes": [{}]},
        {"year": "2024", "period": "M13", "value": "99.0", "footnotes": []},
    ]}]}}
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=payload)

    obs = bls.BlsClient("key", _http(bls, handler)).fetch(["SYN"], 2025, 2025)
    assert [(o.period, o.preliminary) for o in obs] == [("2025-02", True), ("2025-01", False)]
    assert seen[0]["registrationkey"] == "key"


def test_bls_splits_years_without_key():
    years = []

    def handler(request):
        body = json.loads(request.content)
        years.append((body["startyear"], body["endyear"]))
        assert "registrationkey" not in body
        return httpx.Response(200, json={"status": "REQUEST_SUCCEEDED", "Results": {"series": []}})

    bls.BlsClient(None, _http(bls, handler)).fetch(["SYN"], 2010, 2025)
    assert years == [("2010", "2019"), ("2020", "2025")]


def test_bls_failure_status():
    payload = {"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold reached"]}
    client = bls.BlsClient(None, _http(bls, lambda r: httpx.Response(200, json=payload)))
    with pytest.raises(ProviderUnavailable, match="threshold"):
        client.fetch(["SYN"], 2025, 2025)


# ---------------------------------------------------------------- BEA
def test_bea_parses_values():
    payload = {"BEAAPI": {"Results": {"Data": [
        {"LineNumber": "1", "SeriesCode": "SYN", "TimePeriod": "2025M01", "DataValue": "1,234.5"},
        {"LineNumber": "2", "SeriesCode": "SYN2", "TimePeriod": "2025M01", "DataValue": "(NA)"},
    ]}}}
    values = bea.BeaClient("k", _http(bea, lambda r: httpx.Response(200, json=payload))).nipa("T1", "M", [2025])
    assert values[0].value == 1234.5 and values[1].value is None


def test_bea_error():
    payload = {"BEAAPI": {"Error": {"APIErrorDescription": "Invalid UserID"}}}
    with pytest.raises(ProviderUnavailable, match="Invalid UserID"):
        bea.BeaClient("k", _http(bea, lambda r: httpx.Response(200, json=payload))).nipa("T1", "M", [2025])


# ---------------------------------------------------------------- Treasury
def test_treasury_auctions_paged():
    pages = {
        "1": {"data": [{"auction_date": "2025-01-07", "security_type": "Note", "security_term": "3-Year",
                        "cusip": "SYN1", "high_yield": "4.2", "bid_to_cover_ratio": "2.5"}],
              "meta": {"total-pages": 2}},
        "2": {"data": [{"auction_date": "2025-01-08", "security_type": "Note", "security_term": "10-Year",
                        "cusip": "SYN2", "high_yield": "null", "bid_to_cover_ratio": "null"}],
              "meta": {"total-pages": 2}},
    }
    client = treasury.TreasuryClient(_http(treasury, lambda r: httpx.Response(200, json=pages[r.url.params["page[number]"]])))
    auctions = client.auctions(date(2025, 1, 1))
    assert len(auctions) == 2 and auctions[1].high_yield is None


def test_treasury_par_yields():
    text = 'Date,"1 Mo","2 Yr","10 Yr"\n01/03/2025,4.3,4.28,4.6\n01/02/2025,4.3,4.25,N/A\n'
    client = treasury.TreasuryClient(_http(treasury, lambda r: httpx.Response(200, text=text)))
    rows = client.par_yields(2025)
    assert ("2025-01-03", "10Y", 4.6) in [(r.date, r.tenor, r.value) for r in rows]
    assert [r.value for r in rows if r.date == "2025-01-02" and r.tenor == "10Y"] == [None]


# ---------------------------------------------------------------- Fed RSS
RSS = b"""<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel>
<item><title>Synthetic speech title</title><link>https://www.federalreserve.gov/newsevents/speech/x.htm</link>
<pubDate>Tue, 09 Dec 2025 15:30:00 GMT</pubDate><category>Speech</category></item>
<item><title>Off-site link</title><link>https://example.org/</link></item>
</channel></rss>"""


def test_fed_rss_parse():
    items = fed.parse_rss("speeches", RSS)
    assert len(items) == 1 and items[0].published_utc == "2025-12-09T15:30:00Z"


def test_fed_rss_rejects_dtd():
    with pytest.raises(ProviderDataError):
        fed.parse_rss("speeches", b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss/>')


# ---------------------------------------------------------------- weekly export
def test_weekly_export_values_and_times():
    payload = [
        {"title": "CPI m/m", "country": "USD", "date": "2025-01-15T08:30:00-05:00", "impact": "High",
         "forecast": "0.3%", "previous": "0.3%"},
        {"title": "Non-Farm Employment Change", "country": "USD", "date": "2025-01-10T08:30:00-05:00",
         "impact": "High", "forecast": "164K", "previous": "227K"},
        {"title": "Bank Holiday", "country": "USD", "date": "2025-01-20T00:00:00-05:00", "impact": "Holiday",
         "forecast": "", "previous": ""},
        {"title": "German CPI", "country": "EUR", "date": "2025-01-15T03:00:00-05:00", "impact": "Low"},
    ]
    client = ffexport.WeeklyExportClient(_http(ffexport, lambda r: httpx.Response(200, json=payload)))
    events = client.this_week()
    assert len(events) == 3
    cpi, nfp, holiday = events
    assert cpi.scheduled_utc == "2025-01-15T13:30:00Z" and cpi.forecast == 0.3 and cpi.unit == "%"
    assert nfp.forecast == 164000 and nfp.previous == 227000
    assert holiday.scheduled_utc is None and holiday.forecast is None


def test_weekly_export_malformed():
    with pytest.raises(ProviderDataError):
        ffexport.parse_weekly({"not": "a list"})


# ---------------------------------------------------------------- Dukascopy
def _bi5(records):
    return lzma.compress(b"".join(struct.pack(">5If", *r) for r in records), format=lzma.FORMAT_ALONE)


def test_dukascopy_decodes_minute_candles():
    spec = dukascopy.INSTRUMENTS["XAUUSD"]
    raw = _bi5([
        (0, 2000_000, 2001_500, 1999_000, 2002_000, 12.5),   # open, close, low, high, vol
        (60, 2001_500, 2001_500, 2001_500, 2001_500, 0.0),   # flat filler minute, skipped
    ])
    candles = dukascopy.decode_minute_candles(raw, date(2025, 1, 2), spec)
    assert len(candles) == 1
    c = candles[0]
    assert (c.open, c.high, c.low, c.close, c.volume) == (2000.0, 2002.0, 1999.0, 2001.5, 12.5)
    assert c.open_time_utc.isoformat() == "2025-01-02T00:00:00+00:00"


def test_dukascopy_rejects_implausible_prices():
    spec = dukascopy.INSTRUMENTS["XAUUSD"]
    raw = _bi5([(0, 2_000_000_000, 2_000_000_000, 2_000_000_000, 2_000_000_000, 1.0)])
    with pytest.raises(ProviderDataError, match="implausible"):
        dukascopy.decode_minute_candles(raw, date(2025, 1, 2), spec)


def test_dukascopy_url_uses_zero_based_month():
    url = dukascopy.day_url(dukascopy.INSTRUMENTS["XAUUSD"], date(2025, 1, 2))
    assert url.endswith("/XAUUSD/2025/00/02/BID_candles_min_1.bi5")


def test_dukascopy_missing_day_is_empty_not_error():
    client = dukascopy.DukascopyClient(_http(dukascopy, lambda r: httpx.Response(404)))
    assert client.minute_candles("XAUUSD", date(2025, 1, 4)) == []


def test_dukascopy_refusal_is_reported():
    client = dukascopy.DukascopyClient(_http(dukascopy, lambda r: httpx.Response(403)))
    with pytest.raises(ProviderUnavailable, match="403"):
        client.minute_candles("XAUUSD", date(2025, 1, 2))
