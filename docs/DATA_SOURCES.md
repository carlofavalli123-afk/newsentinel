# Data sources

Every source below is free to use without a payment method. Limits marked *to verify* are confirmed against the live service in Phase 2 before code depends on them.

| Source | Data | Key | Limits | Terms summary |
| --- | --- | --- | --- | --- |
| FRED (St. Louis Fed) | Actual values, daily 2Y/10Y yields, release dates | Free | 120 requests/min (*to verify*) | Some third-party series carry their own copyright |
| ALFRED (same API) | Vintages: value as first published, revisions | Free | Same as FRED | As FRED |
| BLS Public Data API v2 | CPI, PPI, payrolls, unemployment, earnings, JOLTS | Free registration, renewed yearly | 500 queries/day, 50 series/query, 50 requests per 10 s | Public domain US government data |
| BEA API | PCE, GDP | Free | *to verify* | Public domain US government data |
| US Treasury (Fiscal Data, TreasuryDirect) | Auctions, daily par yield curve | None | *to verify* | Public domain US government data |
| Federal Reserve (RSS, FOMC calendar) | Statements, minutes, speeches | None | None published | Public domain US government content |
| Dukascopy historical datafeed | XAUUSD ticks from 2003, US Dollar Index CFD from Dec 2017, IEF ETF from Feb 2018 | None | Hourly files, current hour unavailable | No specific licence published; downloaded for personal local use only, never redistributed |
| Forex Factory weekly export | This week's schedule, forecast, previous | None | Current week only | Terms forbid copying or redistributing their database; used for personal local capture only |

Rejected: FinanceCalendar.com (consensus only on paid plans), Twelve Data (free plan excludes commodities and is non-display only), Trading Economics, Econoday and Investing.com (paid or scraping forbidden), and a Hugging Face Forex Factory dataset (scraped; licence label does not override the source's terms).
