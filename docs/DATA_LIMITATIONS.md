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
