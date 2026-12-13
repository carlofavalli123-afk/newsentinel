"""Confidence score (0-100), separate from the directional probabilities.

Confidence measures how much the evidence behind a forecast can be trusted, not how likely
the forecast direction is. A 72% LONG probability built on 9 past events gets a low
confidence score; the same probability built on 200 well-calibrated events gets a high one.

Components (weights sum to 100):
- sample size (30): log-scaled number of comparable past events, full at 90 events;
- calibration (20): 1 - expected calibration error / 0.20, from the walk-forward backtest
  of this horizon; 0.5 when there is no backtest yet;
- historical skill (20): Brier skill against always predicting the base rates, clipped to
  [0, 1]; 0.5 when unknown;
- model agreement (15): 1 - total variation distance between statistical and ML forecasts;
  0.5 when only one model is available;
- data quality (15): market context completeness (minus 0.1 per limitation) and whether a
  consensus was captured.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

WEIGHTS = {"sample": 30, "calibration": 20, "skill": 20, "agreement": 15, "data": 15}
FULL_SAMPLE = 90


@dataclass(frozen=True)
class ConfidenceInputs:
    sample_size: int
    calibration_error: float | None
    brier_skill: float | None
    agreement: float | None
    context_limitations: int
    has_consensus: bool


def components(x: ConfidenceInputs) -> dict[str, float]:
    sample = min(1.0, math.log1p(x.sample_size) / math.log1p(FULL_SAMPLE))
    calib = 0.5 if x.calibration_error is None else max(0.0, 1 - x.calibration_error / 0.20)
    skill = 0.5 if x.brier_skill is None else max(0.0, min(1.0, x.brier_skill * 5))
    agree = 0.5 if x.agreement is None else max(0.0, min(1.0, x.agreement))
    data = max(0.0, 1.0 - 0.1 * x.context_limitations) * (1.0 if x.has_consensus else 0.8)
    return {"sample": sample, "calibration": calib, "skill": skill, "agreement": agree,
            "data": data}


def confidence_score(x: ConfidenceInputs) -> float:
    parts = components(x)
    return round(sum(WEIGHTS[k] * v for k, v in parts.items()), 1)
