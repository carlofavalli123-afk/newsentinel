"""Market Context: the gold, dollar and yield picture as of now, from stored data only."""

from __future__ import annotations

from datetime import timedelta

from newsintel.market.context import DXY, GOLD, build_context
from newsintel.market.store import instrument_id
from newsintel.timeutil import parse_utc_iso
from newsintel.ui import queries, theme
from newsintel.ui.charts import LineChart
from newsintel.ui.fmt import local_dt, num, signed
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, TileRow, muted

CHART_DAYS = 10


def _series(conn, key, now):
    try:
        inst = instrument_id(conn, *key)
    except Exception:
        return []
    rows = queries.price_series(conn, inst, now - timedelta(days=CHART_DAYS), now)
    return [(parse_utc_iso(h + ":00:00Z").timestamp(), v) for h, v in rows]


class MarketPage(Page):
    title = "Market Context"
    subtitle = ("Computed only from bars already closed. Volume is Dukascopy tick volume "
                "(provider activity, not exchange volume). The dollar index is a CFD proxy.")

    def build(self) -> None:
        self.tiles = TileRow([
            "Price", "Change 1h", "Change 4h", "Change 1d", "Change 5d", "Trend",
            "ATR 1h", "ATR 1d", "RSI 1h", "RSI 1d", "Structure 1h", "Volatility",
            "EMA 50 / 200 (1h)", "SMA 20 / 50 / 200 (1d)", "Range 1d", "Range 5d / 20d",
            "Dollar index", "US 2Y / 10Y", "Corr. gold-dollar", "Corr. gold-10Y"], columns=5)
        self.body.addWidget(self.tiles)
        levels = Card("Support and resistance (swing clusters)")
        self.levels = muted("")
        levels.add(self.levels)
        self.body.addWidget(levels)
        chart_card = Card(f"XAUUSD hourly closes, last {CHART_DAYS} days")
        self.chart = LineChart(y_label="USD")
        chart_card.add(self.chart)
        self.body.addWidget(chart_card)
        dxy_card = Card(f"Dollar index proxy, last {CHART_DAYS} days")
        self.dxy_chart = LineChart()
        dxy_card.add(self.dxy_chart)
        self.body.addWidget(dxy_card)
        lim = Card("Limitations")
        self.limits = muted("")
        lim.add(self.limits)
        self.body.addWidget(lim)

    def refresh(self) -> None:
        now = self.ctx.now()

        def work(conn, _report):
            return build_context(conn, now), _series(conn, GOLD, now), _series(conn, DXY, now)

        self.ctx.jobs.submit(work, self._show,
                             lambda msg: self.show_error(f"Market context unavailable: {msg}"))

    def _show(self, result) -> None:
        c, gold, dxy = result
        t = self.tiles.tiles
        t["Price"].set(num(c.price), f"as of {local_dt(c.price_time_utc)}; lag "
                       f"{num(c.data_lag_minutes, 0)} min")
        for name, value in (("Change 1h", c.change_1h_pct), ("Change 4h", c.change_4h_pct),
                            ("Change 1d", c.change_1d_pct), ("Change 5d", c.change_5d_pct)):
            color = None if value is None else (theme.LONG if value > 0 else theme.SHORT)
            t[name].set(signed(value, 2, "%"), "", color)
        t["Trend"].set(c.trend, "price vs 50/200-day averages",
                       {"bullish": theme.LONG, "bearish": theme.SHORT}.get(c.trend))
        t["ATR 1h"].set(num(c.atr_1h), "Wilder, 14 bars")
        t["ATR 1d"].set(num(c.atr_1d), "Wilder, 14 bars")
        t["RSI 1h"].set(num(c.rsi_1h, 1))
        t["RSI 1d"].set(num(c.rsi_1d, 1))
        t["Structure 1h"].set(c.structure_1h, "swing highs and lows")
        t["Volatility"].set(c.volatility_regime, f"realised 1d {num(c.realized_vol_1d_pct, 2)}%")
        t["EMA 50 / 200 (1h)"].set(f"{num(c.ema_50_1h)} / {num(c.ema_200_1h)}")
        t["SMA 20 / 50 / 200 (1d)"].set(num(c.sma_20_1d),
                                        f"{num(c.sma_50_1d)} / {num(c.sma_200_1d)}")
        t["Range 1d"].set(f"{num(c.low_1d)} – {num(c.high_1d)}")
        t["Range 5d / 20d"].set(f"{num(c.low_5d)} – {num(c.high_5d)}",
                                f"20d {num(c.low_20d)} – {num(c.high_20d)}")
        t["Dollar index"].set(num(c.dxy, 3), f"1d {signed(c.dxy_change_1d_pct, 2, '%')} · 5d "
                              f"{signed(c.dxy_change_5d_pct, 2, '%')}")
        t["US 2Y / 10Y"].set(f"{num(c.ust2y)} / {num(c.ust10y)}",
                             f"5d {signed(c.ust2y_change_5d_bp, 0)} / "
                             f"{signed(c.ust10y_change_5d_bp, 0)} bp (daily, published next day)")
        t["Corr. gold-dollar"].set(num(c.corr_gold_dxy_1h_20d), "1h returns, 20 days")
        t["Corr. gold-10Y"].set(num(c.corr_gold_10y_1d_60d), "daily, 60 days")
        self.levels.setText(f"Support: {', '.join(num(x) for x in c.support) or '—'}\n"
                            f"Resistance: {', '.join(num(x) for x in c.resistance) or '—'}")
        self.limits.setText("\n".join(f"• {x}" for x in c.limitations) or "None.")
        self.chart.clear_all()
        if gold:
            self.chart.add_series([x for x, _ in gold], [y for _, y in gold], "XAUUSD")
            for level in c.support:
                self.chart.add_level(level, theme.LONG, "S")
            for level in c.resistance:
                self.chart.add_level(level, theme.SHORT, "R")
        self.dxy_chart.clear_all()
        if dxy:
            self.dxy_chart.add_series([x for x, _ in dxy], [y for _, y in dxy], "Dollar index",
                                      theme.INFO)
