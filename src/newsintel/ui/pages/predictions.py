"""AI Predictions: every upcoming event with its latest stored prediction."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QWidget

from newsintel.ui import queries, theme
from newsintel.ui.fmt import DASH, local_dt, num, pct
from newsintel.ui.pages.base import Page
from newsintel.ui.pages.prediction_detail import PredictionDetail
from newsintel.ui.widgets import Card, DataTable, muted


class PredictionsPage(Page):
    title = "AI Predictions"
    subtitle = ("Pre-release forecasts for the next 7 days. Each is stored unchanged; a new "
                "version is added only when the forecast changes materially.")

    def build(self) -> None:
        row = QHBoxLayout()
        left = Card("Upcoming events")
        self.list = DataTable(["Release", "Event", "1h", "LONG", "SHORT", "Conf."])
        self.list.setMinimumWidth(460)
        self.list.setMinimumHeight(520)
        self.list.itemSelectionChanged.connect(self._select)
        left.add(self.list, 1)
        self.empty = muted("")
        left.add(self.empty)
        self.detail = PredictionDetail()
        row.addWidget(left, 2)
        row.addWidget(self.detail, 5)
        holder = QWidget()
        holder.setLayout(row)
        self.body.addWidget(holder)

    def refresh(self) -> None:
        preds = queries.latest_predictions(self.ctx.conn, self.ctx.now())
        rows, colors = [], []
        for p in preds:
            ok = p["status"] == "ok"
            rows.append((local_dt(p["scheduled_at_utc"]), p["name"],
                         p["direction"] if ok else "INSUFFICIENT DATA",
                         pct(p["p_long"]) if ok else DASH, pct(p["p_short"]) if ok else DASH,
                         num(p["confidence"], 0) if ok else DASH))
            colors.append((None, None, theme.DIRECTION_COLORS.get(p["direction"], theme.MUTED)))
        current = self.list.selected_key()
        self.list.set_rows(rows, keys=[p["id"] for p in preds], colors=colors)
        self.empty.setText("" if preds else "No upcoming events with a prediction yet. "
                           "Predictions appear after synchronisation, up to 7 days ahead.")
        keys = self.list.row_keys
        if keys:
            self.list.selectRow(keys.index(current) if current in keys else 0)
        else:
            self.detail.show_prediction(self.ctx.conn, None)

    def _select(self) -> None:
        self.detail.show_prediction(self.ctx.conn, self.list.selected_key())
