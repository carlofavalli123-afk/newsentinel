# Data limitations

NEWSINTEL never fills these gaps with estimates. Each is shown in the app's data-availability view.

| Data | Status | Handling |
| --- | --- | --- |
| Historical consensus before NEWSINTEL's first run | No free licensed source | Events flagged as missing consensus and excluded from surprise-based training. A separately labelled model expectation may be shown. |
| Consensus going forward | Captured by the app from the weekly export while it is open | Opening the app at least once a week before releases keeps coverage complete. |
| Intraday 2Y and 10Y Treasury yields | No free source | Daily yields; intraday direction from IEF and T-Bond CFD proxies, labelled as proxies. |
| ICE US Dollar Index (DXY) | Licensed by ICE | Dukascopy dollar index CFD, labelled as a proxy. |
| Live XAUUSD price | No free real-time feed | Last complete Dukascopy hour; the lag is displayed. |
| Market volume | OTC instrument, no central volume | Dukascopy tick volume, labelled as provider tick volume. |
| ISM Manufacturing and Services PMI values | No API, licensed data | Release schedule only. |
| Conference Board Consumer Confidence | Proprietary | Schedule only; University of Michigan sentiment used instead. |
| Fed speech times | Not always published | Unknown times stay unknown. |
| Treasury auction tail | Requires when-issued yields, not free | Auction results stored without tail. |
| CME FedWatch probabilities | No free API | Not used. |

## Notes on derived values

- Headlines such as CPI m/m are computed from FRED's published index levels on the day of
  release. Because those levels are rounded, a derived headline can differ from the
  agency's own figure by 0.1.
- Release times combine the ALFRED first-vintage date with the agency's standard release
  time. A date outside the expected window, or on a weekend, leaves the time unknown.
- FRED does not label values as "final". NEWSINTEL marks the first print as preliminary and
  later changes as revised.
- Fed speeches and FOMC minutes come from the Fed's RSS feeds, which only list recent
  items, and use the publication time on federalreserve.gov.
- ISM PMIs, Conference Board Consumer Confidence and University of Michigan sentiment are
  scheduled from the weekly export only, without actual values.
- Economic history needs a free FRED key. Without it the economic calendar is reported as
  unavailable and prices, yields, auctions and Fed items still sync.
