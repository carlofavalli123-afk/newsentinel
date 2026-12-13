"""Dukascopy public historical datafeed: 1-minute bid candles, one LZMA file per UTC day.

File layout (big-endian, 24 bytes per candle): seconds from 00:00 UTC (uint32), open,
close, low, high (uint32 price points), volume (float32). Prices are integer points
divided by the instrument's divisor.

Volume is Dukascopy's own liquidity-pool tick volume, not market volume.
Terms: no specific licence is published for this feed. NEWSINTEL downloads it to the
user's computer for personal analysis and never redistributes it. If Dukascopy refuses
automated access, NEWSINTEL reports the source as unavailable; it never tries to get
around access controls.
"""

from __future__ import annotations

import lzma
import struct
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from newsintel.providers.base import HttpClient, ProviderDataError, ProviderUnavailable, RateLimit

BASE = "https://datafeed.dukascopy.com/datafeed"
_RECORD = struct.Struct(">5If")


@dataclass(frozen=True)
class InstrumentSpec:
    feed_symbol: str            # path segment in the datafeed
    display_symbol: str         # Dukascopy's own instrument name
    canonical: str
    divisor: float
    plausible_range: tuple[float, float]
    first_day: date
    is_proxy: bool


INSTRUMENTS: dict[str, InstrumentSpec] = {
    "XAUUSD": InstrumentSpec("XAUUSD", "XAU/USD", "XAUUSD", 1000.0, (200.0, 20000.0),
                             date(2003, 5, 5), False),
    "DOLLARIDXUSD": InstrumentSpec("DOLLARIDXUSD", "DOLLAR.IDX/USD", "DXY_PROXY", 1000.0,
                                   (50.0, 200.0), date(2017, 12, 1), True),
    "IEFUSUSD": InstrumentSpec("IEFUSUSD", "IEF.US/USD", "UST7_10Y_ETF_PROXY", 1000.0,
                               (40.0, 200.0), date(2018, 2, 1), True),
}


@dataclass(frozen=True)
class Candle:
    open_time_utc: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None


def make_http(transport=None, sleep=None) -> HttpClient:
    kwargs = {"transport": transport}
    if sleep is not None:
        kwargs["sleep"] = sleep
    # The datafeed times out or answers 503 when requested too quickly (seen in the live
    # CI check): keep at most two requests a second and back off patiently (up to ~2.5 min).
    return HttpClient("dukascopy", rate_limit=RateLimit(0.5), timeout_s=45.0, retries=5,
                      backoff_s=5.0, **kwargs)


def day_url(spec: InstrumentSpec, day: date, side: str = "BID") -> str:
    # Months are zero-based in the datafeed path.
    return (f"{BASE}/{spec.feed_symbol}/{day.year:04d}/{day.month - 1:02d}/{day.day:02d}/"
            f"{side}_candles_min_1.bi5")


def decode_minute_candles(raw: bytes, day: date, spec: InstrumentSpec) -> list[Candle]:
    if not raw:
        return []  # no trading that day (weekend or holiday)
    try:
        data = lzma.decompress(raw)
    except lzma.LZMAError as exc:
        raise ProviderDataError(f"dukascopy: cannot decompress {spec.feed_symbol} {day}") from exc
    if len(data) % _RECORD.size:
        raise ProviderDataError(f"dukascopy: truncated file {spec.feed_symbol} {day}")
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    low_ok, high_ok = spec.plausible_range
    candles = []
    for secs, o, c, lo, hi, vol in _RECORD.iter_unpack(data):
        if secs >= 86400 or secs % 60:
            raise ProviderDataError(f"dukascopy: bad candle offset {secs} on {day}")
        prices = [p / spec.divisor for p in (o, hi, lo, c)]
        if vol == 0 and o == c == lo == hi:
            continue  # flat filler minute with no ticks: not an observation
        if any(not low_ok <= p <= high_ok for p in prices):
            raise ProviderDataError(
                f"dukascopy: implausible {spec.canonical} price {prices} on {day}; "
                "check the instrument divisor")
        op, hp, lp, cp = prices
        if not (hp >= max(op, cp) and lp <= min(op, cp)):
            raise ProviderDataError(f"dukascopy: inconsistent OHLC on {day}")
        candles.append(Candle(start + timedelta(seconds=secs), op, hp, lp, cp,
                              float(vol) if vol > 0 else None))
    return candles


class DukascopyClient:
    def __init__(self, http: HttpClient) -> None:
        self.http = http

    def minute_candles(self, symbol: str, day: date) -> list[Candle]:
        spec = INSTRUMENTS[symbol]
        if day < spec.first_day:
            return []
        if day >= datetime.now(UTC).date():
            raise ValueError("the current UTC day is not published yet")
        try:
            response = self.http.get(day_url(spec, day))
        except ProviderUnavailable as exc:
            if "HTTP 404" in str(exc):
                return []  # no file for that day
            raise
        return decode_minute_candles(response.content, day, spec)
