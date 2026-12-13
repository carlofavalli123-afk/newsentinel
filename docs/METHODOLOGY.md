# Model methodology

NEWSINTEL forecasts how XAUUSD reacts to a scheduled US release, 5 minutes to 4 hours after it, as probabilities of LONG (up), SHORT (down) and NEUTRAL. It shows INSUFFICIENT DATA instead of probabilities when the evidence is too thin.

## Measuring past reactions (method r1)

- Start price: close of the last 1-minute Dukascopy XAU/USD bid bar ending at or before the release time.
- End price: close of the last bar ending at or before release + horizon.
- Either bar more than 15 minutes away from its target time: the reaction is not measured.
- NEUTRAL band: 0.25 x ATR(14 hourly bars before the release) x sqrt(horizon / 60 minutes). A move inside the band is NEUTRAL, above it LONG, below it SHORT.

## Statistical model

For each event type and horizon, direction frequencies from past reactions are shrunk towards the frequencies of all events at that horizon with a prior worth 10 observations:

```
p(class) = (count(class) + 10 x base_rate(class)) / (n + 10)
```

- Fewer than 8 comparable events: INSUFFICIENT DATA.
- Fewer than 30: probabilities are shown and marked as not statistically reliable.
- Expected move: average |move| / pre-event ATR, multiplied by the current ATR.
- Spike probability: share of past reactions larger than twice the neutral band.
- Reversal / continuation: among past releases where both the 5-minute and the horizon reaction were directional, the share that changed / kept direction.

## Machine-learning model

Multinomial logistic regression (scikit-learn) on features known before the release: event type and category, importance, the theoretical sign of a positive surprise, horizon, pre-event ATR, gold and dollar 5-day changes, consensus minus previous (when a consensus was captured), release hour, and regime labels (gold trend, dollar trend, inflation level, rate level, Fed easing/tightening). It never sees the released value, the surprise, or any price after the release. It needs at least 300 training rows.

## Hybrid model

The active model version blends the two: `p = (1 - w) x p_statistical + w x p_ML`. The weight `w` is part of the model version and only changes when self-learning validates a better one out of sample.

## Validation

Walk-forward only: each forecast in a backtest uses reactions whose full horizon had ended before the forecast event. No random splits.

Metrics: accuracy, directional accuracy (ignoring NEUTRAL), precision/recall/F1 per class, Brier score, log loss, and calibration (expected calibration error over 5 bins of the top-class probability). Each metric is shown with its sample size.

## Confidence score (0-100)

Separate from the probabilities. It measures how far the evidence can be trusted.

| Component | Weight | Score |
| --- | --- | --- |
| Sample size | 30 | log(1 + n) / log(91), capped at 1 |
| Calibration | 20 | 1 - ECE / 0.20 from the walk-forward backtest; 0.5 if no backtest yet |
| Historical skill | 20 | Brier skill vs base rates x 5, clipped to [0, 1] (20% skill = full); 0.5 if unknown |
| Model agreement | 15 | 1 - total variation distance between statistical and ML forecasts; 0.5 with one model |
| Data quality | 15 | 1 - 0.1 per market-context limitation, x 0.8 without a captured consensus |

A high confidence score is not a guarantee.

## Predictions

Generated for scheduled events in the next 7 days with a known release time, stored immutably with the market context, features, reasons and invalidation factors. A new prediction is stored only when a probability moves by 10 points or more, or a horizon switches between a forecast and INSUFFICIENT DATA.

## Evaluation (method e1)

Once a prediction's horizon has closed and the event's reaction has been measured, a new
evaluation row records the actual direction, the move, the maximum favourable and adverse
excursion and whether the call was right. Predictions marked INSUFFICIENT DATA are
evaluated too, with no hit/miss score, so they never flatter or hurt the record. Neither
predictions nor evaluations are ever changed or deleted.

## Performance reports

Live performance (evaluated predictions only) is reported overall and by horizon, event
type, model version, volatility regime (terciles of the pre-release 1h ATR) and month.
Each figure shows the number of forecasts behind it. A snapshot is stored whenever new
evaluations arrive, so the trend over time is kept. Brier skill compares the model with
always forecasting the observed base rates and needs at least 20 forecasts.

The confidence score uses live calibration and skill for a horizon once it has 30
evaluated forecasts; until then it uses the walk-forward backtest of the active model.

## Retraining

While the application is open, a retraining assessment runs at most once a week, or sooner
after 25 newly measured events. The current history (only outcomes already known) is frozen
as a dataset version with a content hash. The active model and each candidate
(statistical, hybrid with ML weight 0.3, hybrid with ML weight 0.6) are replayed with the
walk-forward backtest over the last two years of events, training on everything known
before each event. For each candidate, the per-event difference in log loss against the
active model is tested with a paired t statistic. A candidate replaces the active model only
if it improves log loss with t > 2 over at least 200 events; otherwise it is rejected. Every
candidate, its training run, its backtest report and the reason for the decision are
stored. The replaced model stays available and can be re-activated (rollback).

## Contrarian detector

For each prediction the detector checks, using only reactions known before the prediction:

- **Theory against history**: after past releases with a captured consensus, did gold move
  in the direction macro theory implies for the surprise? Needs 20 releases; significant
  when the one-proportion z statistic is below -2.
- **Priced in**: when gold has run unusually far over the 5 days before the release (top
  third for that event), did it reverse more often than after other releases? Needs 15
  similar runs; significant when the two-proportion z statistic is above 2. A significant
  reversal after a rally is labelled "buy the rumour, sell the news", after a sell-off
  "sell the rumour, buy the news".
- **Context**: whether the dollar index (5-day move of 0.5% or more), the 10-year yield
  (10 bp or more), the gold trend and the daily RSI (70/30) confirm or contradict the
  expected direction. These are warnings about the present, not historical evidence.

A contrarian conclusion is stored with the prediction only when at least one historical
check is significant and at least one more item points the same way. Otherwise the
prediction states that there is no supported contrarian signal, and the evidence is still
listed with its sample sizes.

## News correlation engine

- **Macro relationships** (CPI and Fed decisions, PCE and rates, NFP and unemployment,
  wages and inflation, Retail Sales and GDP, GDP and the Fed): Spearman rank correlation
  between each release's change versus its previous value and the change of the most recent
  earlier release of the other indicator. Reported from 12 pairs.
- **Event combinations** (for example NFP with the unemployment rate, CPI with PPI in the
  same week): gold's 1-hour move, in multiples of the pre-release 1h ATR, when both
  releases imply the same gold direction against when they conflict. Welch t statistic,
  10 releases in each group.
- **Market correlations**: daily gold returns against the dollar index proxy returns and
  10-year yield changes, over the full period and as a rolling 60-day series.

All of these are associations, labelled as such; none shows cause and effect.

## Prediction leaderboard

Evaluated forecasts are grouped by event type, category, horizon and model version, and can
be filtered by date and event type. Groups with fewer than 30 scored forecasts are listed
but never ranked. Ranking uses the lower bound of the 95% Wilson interval of accuracy, so a
high hit rate on a few forecasts does not outrank a similar rate on many. Each entry shows
accuracy, directional accuracy, Brier skill, calibration error, mean confidence and the
number of forecasts.
