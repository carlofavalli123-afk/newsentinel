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
