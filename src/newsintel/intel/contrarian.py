"""Contrarian detector: when may the market react against the expected direction?

Every check produces an :class:`Evidence` item with its sample size. Context checks (dollar,
yields, trend, RSI) only describe the present and are reported as warnings. A contrarian
*conclusion* is drawn only when a historical check is statistically significant
(|z| > 2 with enough events) and at least one other item points the same way; otherwise
the result says that there is no supported contrarian signal.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from newsintel.intel._stats import z_one_proportion, z_two_proportions
from newsintel.market.context import MarketContext

HORIZON = 60
MIN_THEORY_EVENTS = 20
MIN_RUN_EVENTS = 15
Z_SIGNIFICANT = 2.0
DXY_MOVE_PCT = 0.5        # 5-day dollar index move considered meaningful
YIELD_MOVE_BP = 10.0      # 5-day 10Y yield move considered meaningful


@dataclass
class Evidence:
    check: str
    finding: str
    supports_contrarian: bool
    historical: bool
    n: int | None = None
    statistic: float | None = None


@dataclass
class ContrarianResult:
    type_code: str
    expected_direction: str | None
    pattern: str | None = None        # e.g. 'buy the rumour, sell the news'
    conclusion: str = "No supported contrarian signal."
    evidence: list[Evidence] = field(default_factory=list)

    @property
    def signal(self) -> bool:
        return self.pattern is not None


def _sign(x: float) -> int:
    return 1 if x > 0 else (-1 if x < 0 else 0)


def theory_vs_history(rows: pd.DataFrame, theory_sign: int | None) -> Evidence | None:
    """Does gold historically react to surprises the way macro theory says?"""
    if not theory_sign:
        return None
    usable = rows[rows["surprise"].notna() & (rows["surprise"] != 0)
                  & (rows["direction"] != "NEUTRAL")]
    n = len(usable)
    if n < MIN_THEORY_EVENTS:
        return Evidence("theory", f"only {n} releases with a captured consensus and a "
                        f"directional reaction; at least {MIN_THEORY_EVENTS} are needed",
                        False, True, n)
    expected = np.where(np.sign(usable["surprise"]) * theory_sign > 0, "LONG", "SHORT")
    agree = int((usable["direction"].to_numpy() == expected).sum())
    z = z_one_proportion(agree, n)
    rate = agree / n
    if z is not None and z < -Z_SIGNIFICANT:
        return Evidence("theory", f"gold moved in the theoretical direction after only "
                        f"{rate:.0%} of {n} surprises: historically contrarian", True, True,
                        n, z)
    verdict = "confirms" if z is not None and z > Z_SIGNIFICANT else "is inconclusive about"
    return Evidence("theory", f"history {verdict} the theoretical reaction "
                    f"({rate:.0%} of {n} surprises)", False, True, n, z)


def priced_in(rows: pd.DataFrame, run_5d_pct: float | None) -> tuple[Evidence | None, str | None]:
    """After a strong pre-release run, has gold tended to reverse on the news?"""
    if run_5d_pct is None:
        return None, None
    history = rows[rows["pre_trend_5d_pct"].notna()]
    if len(history) < 3 * MIN_RUN_EVENTS:
        return Evidence("priced_in", f"only {len(history)} past releases with a known "
                        "pre-release trend", False, True, len(history)), None
    threshold = float(history["pre_trend_5d_pct"].abs().quantile(2 / 3))
    if abs(run_5d_pct) < threshold:
        return Evidence("priced_in", f"the 5-day move ({run_5d_pct:+.2f}%) is not unusually "
                        f"strong for this event (threshold {threshold:.2f}%)", False, True,
                        len(history)), None
    run = _sign(run_5d_pct)
    against = "SHORT" if run > 0 else "LONG"
    decided = history[history["direction"] != "NEUTRAL"]
    strong = decided[(np.sign(decided["pre_trend_5d_pct"]) == run)
                     & (decided["pre_trend_5d_pct"].abs() >= threshold)]
    rest = decided.drop(strong.index)
    if len(strong) < MIN_RUN_EVENTS:
        return Evidence("priced_in", f"only {len(strong)} past releases followed a similar "
                        "run", False, True, len(strong)), None
    s1, s2 = int((strong["direction"] == against).sum()), int((rest["direction"] == against).sum())
    z = z_two_proportions(s1, len(strong), s2, len(rest))
    r1 = s1 / len(strong)
    r2 = s2 / len(rest) if len(rest) else float("nan")
    if z is not None and z > Z_SIGNIFICANT:
        pattern = ("buy the rumour, sell the news" if run > 0
                   else "sell the rumour, buy the news")
        return Evidence("priced_in", f"after similar runs gold reversed {r1:.0%} of the time "
                        f"(n={len(strong)}) against {r2:.0%} otherwise", True, True,
                        len(strong), z), pattern
    return Evidence("priced_in", f"after similar runs gold reversed {r1:.0%} of the time "
                    f"(n={len(strong)}), not significantly more than {r2:.0%} otherwise",
                    False, True, len(strong), z), None


def context_checks(ctx: MarketContext, expected: str) -> list[Evidence]:
    """Present-moment confirmations and contradictions (warnings, not conclusions)."""
    out: list[Evidence] = []
    want = 1 if expected == "LONG" else -1
    if ctx.dxy_change_5d_pct is None:
        out.append(Evidence("dxy", "dollar index trend unavailable", False, False))
    elif abs(ctx.dxy_change_5d_pct) >= DXY_MOVE_PCT:
        confirms = _sign(ctx.dxy_change_5d_pct) == -want
        out.append(Evidence("dxy", f"dollar index {ctx.dxy_change_5d_pct:+.2f}% over 5 days "
                            f"{'confirms' if confirms else 'contradicts'} a {expected} reaction",
                            not confirms, False))
    if ctx.ust10y_change_5d_bp is None:
        out.append(Evidence("yields", "10-year yield trend unavailable", False, False))
    elif abs(ctx.ust10y_change_5d_bp) >= YIELD_MOVE_BP:
        confirms = _sign(ctx.ust10y_change_5d_bp) == -want
        out.append(Evidence("yields", f"10-year yield {ctx.ust10y_change_5d_bp:+.0f} bp over "
                            f"5 days {'confirms' if confirms else 'contradicts'} a {expected} "
                            "reaction", not confirms, False))
    if ctx.trend in ("bullish", "bearish"):
        against = (ctx.trend == "bullish") != (expected == "LONG")
        out.append(Evidence("trend", f"gold trend is {ctx.trend}"
                            + (f", against the expected {expected}" if against else ""),
                            against, False))
    if ctx.rsi_1d is not None:
        if expected == "LONG" and ctx.rsi_1d >= 70:
            out.append(Evidence("rsi", f"daily RSI {ctx.rsi_1d:.0f}: overbought before a "
                                "LONG call", True, False))
        elif expected == "SHORT" and ctx.rsi_1d <= 30:
            out.append(Evidence("rsi", f"daily RSI {ctx.rsi_1d:.0f}: oversold before a "
                                "SHORT call", True, False))
    return out


def detect(frame: pd.DataFrame, type_code: str, theory_sign: int | None,
           ctx: MarketContext, probabilities: dict[str, float] | None) -> ContrarianResult:
    """``frame`` must hold only reactions known before now (see ``known_before``)."""
    expected = None
    if probabilities:
        top = max(("LONG", "SHORT"), key=lambda c: probabilities[c])
        expected = top if probabilities[top] > probabilities["NEUTRAL"] else None
    result = ContrarianResult(type_code, expected)
    rows = frame[(frame["type_code"] == type_code) & (frame["horizon"] == HORIZON)]
    theory = theory_vs_history(rows, theory_sign)
    if theory:
        result.evidence.append(theory)
    run, pattern = priced_in(rows, ctx.change_5d_pct)
    if run:
        result.evidence.append(run)
    if expected:
        result.evidence += context_checks(ctx, expected)
    historical = [e for e in result.evidence if e.historical and e.supports_contrarian]
    others = [e for e in result.evidence if e.supports_contrarian and e not in historical[:1]]
    if historical and others:
        result.pattern = pattern or ("contrarian reaction" if historical[0].check == "theory"
                                     else "unexpected market response")
        result.conclusion = (f"Possible {result.pattern}: "
                             + "; ".join(e.finding for e in [historical[0], *others]) + ".")
    elif historical:
        result.conclusion = ("Historical evidence of a contrarian reaction, but nothing else "
                             "currently points the same way: no conclusion drawn.")
    elif any(e.supports_contrarian for e in result.evidence):
        result.conclusion = ("Context warnings only; history does not support a contrarian "
                             "reaction: no conclusion drawn.")
    return result
