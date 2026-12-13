"""Forecast quality metrics for three-class (LONG/SHORT/NEUTRAL) probability forecasts."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

CLASSES = ("LONG", "SHORT", "NEUTRAL")
EPS = 1e-12


@dataclass
class ClassScores:
    precision: float | None
    recall: float | None
    f1: float | None
    support: int


@dataclass
class CalibrationBin:
    low: float
    high: float
    count: int
    mean_predicted: float | None
    observed_rate: float | None


@dataclass
class MetricsReport:
    n: int
    accuracy: float | None = None
    directional_accuracy: float | None = None
    directional_n: int = 0
    brier: float | None = None
    log_loss: float | None = None
    macro_f1: float | None = None
    per_class: dict[str, ClassScores] = field(default_factory=dict)
    calibration: list[CalibrationBin] = field(default_factory=list)
    calibration_error: float | None = None   # expected calibration error


def evaluate(probs: list[dict[str, float]], outcomes: list[str], bins: int = 5) -> MetricsReport:
    """``probs`` holds one {class: probability} dict per forecast; ``outcomes`` the classes
    that happened. Every metric reports how many observations support it."""
    if len(probs) != len(outcomes):
        raise ValueError("probs and outcomes differ in length")
    n = len(outcomes)
    report = MetricsReport(n=n)
    if n == 0:
        return report
    predicted = [max(CLASSES, key=lambda c: p[c]) for p in probs]
    report.accuracy = sum(a == b for a, b in zip(predicted, outcomes, strict=True)) / n
    directional = [(p, o) for p, o in zip(predicted, outcomes, strict=True)
                   if p != "NEUTRAL" and o != "NEUTRAL"]
    report.directional_n = len(directional)
    if directional:
        report.directional_accuracy = sum(p == o for p, o in directional) / len(directional)
    report.brier = sum(sum((p[c] - (o == c)) ** 2 for c in CLASSES)
                       for p, o in zip(probs, outcomes, strict=True)) / n
    pairs = list(zip(probs, outcomes, strict=True))
    report.log_loss = -sum(math.log(max(p[o], EPS)) for p, o in pairs) / n
    f1s = []
    for c in CLASSES:
        tp = sum(p == c and o == c for p, o in zip(predicted, outcomes, strict=True))
        fp = sum(p == c and o != c for p, o in zip(predicted, outcomes, strict=True))
        fn = sum(p != c and o == c for p, o in zip(predicted, outcomes, strict=True))
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        f1 = (2 * precision * recall / (precision + recall)
              if precision and recall else (0.0 if precision is not None or recall is not None
                                            else None))
        report.per_class[c] = ClassScores(precision, recall, f1, tp + fn)
        if f1 is not None:
            f1s.append(f1)
    report.macro_f1 = sum(f1s) / len(f1s) if f1s else None
    report.calibration, report.calibration_error = calibration(probs, outcomes, bins)
    return report


def calibration(probs, outcomes, bins: int = 5) -> tuple[list[CalibrationBin], float | None]:
    """Reliability of the top-class probability: do 70% calls come true ~70% of the time?"""
    edges = [i / bins for i in range(bins + 1)]
    rows: list[list[tuple[float, bool]]] = [[] for _ in range(bins)]
    for p, o in zip(probs, outcomes, strict=True):
        top = max(CLASSES, key=lambda c: p[c])
        idx = min(int(p[top] * bins), bins - 1)
        rows[idx].append((p[top], top == o))
    out, ece, total = [], 0.0, len(outcomes)
    for i, items in enumerate(rows):
        if items:
            mean_p = sum(x for x, _ in items) / len(items)
            rate = sum(hit for _, hit in items) / len(items)
            ece += len(items) / total * abs(mean_p - rate)
            out.append(CalibrationBin(edges[i], edges[i + 1], len(items), mean_p, rate))
        else:
            out.append(CalibrationBin(edges[i], edges[i + 1], 0, None, None))
    return out, (ece if total else None)
