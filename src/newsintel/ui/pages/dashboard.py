"""Dashboard: what is coming, what the models expect, and how reliable they have been."""

from __future__ import annotations

from PySide6.QtWidgets import QGridLayout, QWidget

from newsintel.learning import performance
from newsintel.market.context import build_context
from newsintel.ui import queries, theme
from newsintel.ui.fmt import DASH, local_dt, num, pct, signed
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, DataTable, TileRow, muted


class DashboardPage(Page):
    title = "Dashboard"
    subtitle = "Upcoming US releases, current predictions and model reliability for XAUUSD."

    def build(self) -> None:
        self.tiles = TileRow(["XAUUSD", "Trend", "ATR 1h", "Dollar index (proxy)", "US 10Y",
                              "Last synchronisation"], columns=6)
        self.body.addWidget(self.tiles)
        grid = QGridLayout()
        grid.setSpacing(14)
        holder = QWidget()
        holder.setLayout(grid)
        self.upcoming = DataTable(["Time", "Event", "Importance", "Previous", "Forecast"])
        self.important = DataTable(["Time", "Event", "Previous", "Forecast"])
        self.predictions = DataTable(["Event", "Release", "1h direction", "LONG", "SHORT",
                                      "NEUTRAL", "Confidence", "Model"])
        self.performance = DataTable(["Source", "Forecasts", "Accuracy", "Directional",
                                      "Brier skill", "Calibration error"])
        self.sync = muted("")
        cards = [("Upcoming economic events (7 days)", self.upcoming, 0, 0),
                 ("Most important upcoming news", self.important, 0, 1),
                 ("Latest predictions (1 hour horizon)", self.predictions, 1, 0),
                 ("Historical model performance", self.performance, 1, 1)]
        for title, table, r, c in cards:
            card = Card(title)
            table.setMinimumHeight(240)
            card.add(table)
            grid.addWidget(card, r, c)
        self.body.addWidget(holder)
        status = Card("Synchronisation status")
        status.add(self.sync)
        self.limitations = muted("")
        status.add(self.limitations)
        self.body.addWidget(status)
        self.body.addStretch(1)

    def refresh(self) -> None:
        conn, now = self.ctx.conn, self.ctx.now()
        self.ctx.jobs.submit(lambda c, _report: build_context(c, now), self._show_context,
                             lambda msg: self.show_error(f"Market context unavailable: {msg}"))
        self._refresh_tables(conn, now)

    def _show_context(self, ctx) -> None:
        t = self.tiles.tiles
        t["XAUUSD"].set(num(ctx.price), f"{local_dt(ctx.price_time_utc)} · Dukascopy bid"
                        if ctx.price else "no price data yet")
        trend_color = {"bullish": theme.LONG, "bearish": theme.SHORT}.get(ctx.trend)
        t["Trend"].set(ctx.trend, f"1d change {signed(ctx.change_1d_pct, 2, '%')}", trend_color)
        t["ATR 1h"].set(num(ctx.atr_1h), f"volatility regime {ctx.volatility_regime}")
        t["Dollar index (proxy)"].set(num(ctx.dxy, 3),
                                      f"5d {signed(ctx.dxy_change_5d_pct, 2, '%')}")
        t["US 10Y"].set(num(ctx.ust10y, 2, "%"),
                        f"5d {signed(ctx.ust10y_change_5d_bp, 0, ' bp')}")
        self.limitations.setText("Market data limitations: " + "; ".join(ctx.limitations)
                                 if ctx.limitations else "")

    def _refresh_tables(self, conn, now) -> None:
        t = self.tiles.tiles
        status = queries.sync_status(conn)
        last = status["last_run"]
        t["Last synchronisation"].set(local_dt(status["last_success"]) if status["last_success"]
                                      else "never",
                                      f"last run: {last['status']}" if last else "")
        events = queries.upcoming(conn, now)
        self.upcoming.set_rows(
            [(local_dt(e["scheduled_at_utc"]), e["name"], e["importance"], num(e["previous"]),
              num(e["consensus"])) for e in events],
            keys=[e["id"] for e in events],
            colors=[(None, None, theme.IMPORTANCE_COLORS[e["importance"]]) for e in events])
        high = [e for e in events if e["importance"] == "high"][:10]
        self.important.set_rows([(local_dt(e["scheduled_at_utc"]), e["name"],
                                  num(e["previous"]), num(e["consensus"])) for e in high])
        preds = queries.latest_predictions(conn, now)
        rows, colors = [], []
        for p in preds:
            ok = p["status"] == "ok"
            rows.append((p["name"], local_dt(p["scheduled_at_utc"]),
                         p["direction"] if ok else "INSUFFICIENT DATA",
                         pct(p["p_long"]) if ok else DASH, pct(p["p_short"]) if ok else DASH,
                         pct(p["p_neutral"]) if ok else DASH,
                         num(p["confidence"], 0) if ok else DASH, p["model"]))
            colors.append((None, None, theme.DIRECTION_COLORS.get(p["direction"], theme.MUTED)))
        self.predictions.set_rows(rows, keys=[p["id"] for p in preds], colors=colors)
        perf_rows = []
        for scope in ("live", "backtest"):
            snap = performance.latest_snapshot(conn, scope)
            if not snap:
                perf_rows.append((scope, 0, DASH, DASH, DASH, DASH))
                continue
            o = snap["overall"]
            perf_rows.append((scope, o.get("n", 0), pct(o.get("accuracy"), 1),
                              pct(o.get("directional_accuracy"), 1),
                              num(o.get("brier_skill"), 3), num(o.get("calibration_error"), 3)))
        self.performance.set_rows(perf_rows)
        lines = [f"Last successful synchronisation: "
                 f"{local_dt(status['last_success']) if status['last_success'] else 'never'}"]
        for f in status["failed"]:
            lines.append(f"Failed: {f['unit']}: {(f['detail'] or '').splitlines()[0][:200]}")
        self.sync.setText("\n".join(lines))
