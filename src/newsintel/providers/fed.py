"""Federal Reserve Board RSS feeds: speeches, testimony and monetary policy releases.

Feeds list: https://www.federalreserve.gov/feeds/
FOMC meeting dates come from FRED release dates (see providers.fred).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

from newsintel.providers.base import HttpClient, ProviderDataError, RateLimit
from newsintel.timeutil import to_utc_iso

BASE = "https://www.federalreserve.gov/feeds"
FEEDS = {
    "speeches": f"{BASE}/speeches.xml",
    "testimony": f"{BASE}/testimony.xml",
    "monetary_policy": f"{BASE}/press_monetary.xml",
    "powell": f"{BASE}/s_t_powell.xml",
}


@dataclass(frozen=True)
class FedItem:
    feed: str
    title: str
    link: str
    published_utc: str | None
    category: str | None


def make_http(transport=None, sleep=None) -> HttpClient:
    kwargs = {"transport": transport}
    if sleep is not None:
        kwargs["sleep"] = sleep
    return HttpClient("fed", rate_limit=RateLimit(0.5), **kwargs)


class FedClient:
    def __init__(self, http: HttpClient) -> None:
        self.http = http

    def feed(self, name: str) -> list[FedItem]:
        return parse_rss(name, self.http.get(FEEDS[name]).content)


def parse_rss(feed: str, content: bytes) -> list[FedItem]:
    head = content[:2048].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise ProviderDataError("fed: DTDs are not accepted in feeds")
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ProviderDataError(f"fed: malformed RSS ({exc})") from exc
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or not link.startswith("https://www.federalreserve.gov/"):
            continue
        pub = item.findtext("pubDate")
        published = None
        if pub:
            try:
                published = to_utc_iso(parsedate_to_datetime(pub.strip()))
            except (TypeError, ValueError):
                published = None
        items.append(FedItem(feed, title, link, published,
                             (item.findtext("category") or "").strip() or None))
    return items
