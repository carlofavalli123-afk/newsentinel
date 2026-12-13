"""Historical News: how gold reacted to each kind of release, and how events relate."""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
from PySide6.QtWidgets import QComboBox, QLabel, QTabWidget, QVBoxLayout, QWidget

from newsintel.intel import correlation
from newsintel.stats.dataset import REGIME_COLUMNS, load_reaction_frame
from newsintel.stats.model import (
    HORIZONS,
    MIN_SAMPLE,
    RELIABLE_SAMPLE,
    horizon_stats,
    known_before,
    regime_breakdown,
)
from newsintel.timeutil import parse_utc_iso
from newsintel.ui import queries, theme
from newsintel.ui.charts import LineChart
from newsintel.ui.fmt import horizon, num, pct, signed
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, DataTable, hbox, muted

CORRELATION_YEARS = 3


def reliability(n: int) -> str:
    if n < MIN_SAMPLE:
        return f"insufficient (< {MIN_SAMPLE})"
    if n < RELIABLE_SAMPLE:
        return f"not reliable (< {RELIABLE_SAMPLE})"
    return "reliable sample"


def _share(stats, direction: str) -> float | None:
    return stats.counts[direction] / stats.n if stats.n else None


def stats_rows(frame: pd.DataFrame, type_code: str) -> list[tuple]:
    rows = []
    for h in HORIZONS:
        s = horizon_stats(frame, type_code, h)
        rows.append((horizon(h), s.n, pct(_share(s, "LONG")), pct(_share(s, "SHORT")),
                     pct(_share(s, "NEUTRAL")), signed(s.mean_up_move_usd),
                     signed(s.mean_down_move_usd),
                     signed(s.mean_move_usd), num(s.mean_move_pct, 3, "%"),
                     num(s.mean_abs_move_usd), num(s.mean_range_usd), pct(s.p_large_spike),
                     pct(s.p_reversal), reliability(s.n)))
    return rows


class HistoricalPage(Page):
    title = "Historical News"
    subtitle = ("Measured XAUUSD reactions (method r1) to past releases. Small samples are "
                "labelled and never presented as reliable.")

    def build(self) -> None:
        self.type = QComboBox()
        for t in queries.event_types(self.ctx.conn):
            self.type.addItem(f"{t['name']} ({t['category']})", t["code"])
        self.type.currentIndexChanged.connect(self._render)
        self.regime = QComboBox()
        for col in REGIME_COLUMNS:
            self.regime.addItem(col.replace("_", " "), col)
        self.regime_h = QComboBox()
        for h in HORIZONS:
            self.regime_h.addItem(horizon(h), h)
        self.regime_h.setCurrentIndex(3)
        self.regime.currentIndexChanged.connect(self._render)
        self.regime_h.currentIndexChanged.connect(self._render)
        self.body.addWidget(hbox(QLabel("Event type"), self.type))
        tabs = QTabWidget()
        self.body.addWidget(tabs)
        reactions = QWidget()
        lay = QVBoxLayout(reactions)
        card = Card("Reactions by horizon")
        self.table = DataTable(["Horizon", "Events", "Bullish", "Bearish", "Neutral",
                                "Avg bullish move", "Avg bearish move", "Avg move (USD)",
                                "Avg move %", "Avg |move|", "Avg range (volatility)",
                                "Large spike", "Reversal vs 5m", "Sample"])
        self.table.setMinimumHeight(250)
        card.add(self.table)
        self.summary = muted("")
        card.add(self.summary)
        lay.addWidget(card)
        rcard = Card("Comparison across environments")
        rcard.add(hbox(QLabel("Environment"), self.regime, QLabel("Horizon"), self.regime_h))
        self.regimes = DataTable(["Environment", "Events", "Bullish", "Bearish", "Neutral",
                                  "Avg move (USD)", "Avg range", "Sample"])
        self.regimes.setMinimumHeight(200)
        rcard.add(self.regimes)
        rcard.add(muted("Environments use only information known before each release: gold "
                        "trend, dollar trend, inflation level, rate level and the direction of "
                        "the last Fed move."))
        lay.addWidget(rcard)
        tabs.addTab(reactions, "Reactions")
        corr = QWidget()
        clay = QVBoxLayout(corr)
        self.macro = DataTable(["Relationship", "Pairs", "Spearman rho", "Finding"])
        self.combos = DataTable(["Combination", "Aligned", "Conflicting", "|move|/ATR aligned",
                                 "|move|/ATR conflicting", "t", "Finding"])
        self.markets = DataTable(["Pair", "Days", "Full period", "Last 60 days"])
        self.corr_chart = LineChart(y_label="60-day correlation")
        for title, w in (("Macro relationships", self.macro),
                         ("Event combinations and gold's 1h reaction", self.combos),
                         ("Market correlations (daily)", self.markets),
                         ("Rolling 60-day correlation", self.corr_chart)):
            c = Card(title)
            w.setMinimumHeight(180)
            c.add(w)
            clay.addWidget(c)
        clay.addWidget(muted(correlation.CAVEAT))
        tabs.addTab(corr, "Correlations")
        self.frame: pd.DataFrame | None = None

    def refresh(self) -> None:
        now = self.ctx.now()

        def work(conn, _report):
            frame = known_before(load_reaction_frame(conn), pd.Timestamp(now))
            start = now - timedelta(days=365 * CORRELATION_YEARS)
            return frame, correlation.analyse(conn, frame, start, now)

        self.summary.setText("Loading…")
        self.ctx.jobs.submit(work, self._loaded,
                             lambda msg: self.show_error(f"History unavailable: {msg}"))

    def _loaded(self, result) -> None:
        self.frame, corr = result
        self._render()
        self.macro.set_rows([(m.title, m.n, num(m.spearman), m.finding) for m in corr["macro"]])
        self.combos.set_rows([(c.title, c.n_aligned, c.n_conflicting,
                               num(c.mean_abs_move_atr_aligned),
                               num(c.mean_abs_move_atr_conflicting),
                               num(c.t_stat), c.finding) for c in corr["combinations"]])
        self.markets.set_rows([(m.pair, m.n_days, num(m.full_period), num(m.last_60d))
                               for m in corr["markets"]])
        self.corr_chart.clear_all()
        colors = [theme.INFO, theme.ACCENT]
        for m, color in zip(corr["markets"], colors, strict=False):
            if m.rolling_60d:
                xs = [parse_utc_iso(d + "T00:00:00Z").timestamp() for d, _ in m.rolling_60d]
                self.corr_chart.add_series(xs, [v for _, v in m.rolling_60d], m.pair, color)

    def _render(self) -> None:
        if self.frame is None:
            return
        code = self.type.currentData()
        frame = self.frame
        self.table.set_rows(stats_rows(frame, code))
        n_events = frame.loc[frame["type_code"] == code, "event_id"].nunique()
        tiers = frame.loc[frame["type_code"] == code, "tier"].value_counts().to_dict() \
            if "tier" in frame else {}
        self.summary.setText(f"{n_events} measured releases "
                             f"({', '.join(f'{v} {k}' for k, v in tiers.items()) or 'none'}). "
                             "'Extended' history (before 2025) has no captured consensus.")
        rows = []
        for s in regime_breakdown(frame, code, self.regime_h.currentData(),
                                  self.regime.currentData()):
            label = s.type_code.split("=", 1)[-1]
            rows.append((label, s.n, pct(_share(s, "LONG")), pct(_share(s, "SHORT")),
                         pct(_share(s, "NEUTRAL")), signed(s.mean_move_usd), num(s.mean_range_usd),
                         reliability(s.n)))
        self.regimes.set_rows(rows)
