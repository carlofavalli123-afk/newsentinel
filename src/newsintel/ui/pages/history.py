"""Prediction History: every prediction ever stored, unchanged, with its evaluation."""

from __future__ import annotations

from datetime import timedelta

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QComboBox, QDateEdit, QDialog, QLabel, QScrollArea, QVBoxLayout

from newsintel.db.predictions import verify_prediction
from newsintel.ui import queries, theme
from newsintel.ui.fmt import DASH, local_dt, num, pct
from newsintel.ui.pages.base import Page
from newsintel.ui.pages.prediction_detail import PredictionDetail
from newsintel.ui.widgets import Card, DataTable, hbox, muted


class HistoryPage(Page):
    title = "Prediction History"
    subtitle = ("Predictions are immutable: each row is exactly as generated before its "
                "release. Double-click a row for the full record and its evaluation.")
    scrollable = False

    def build(self) -> None:
        self.start = QDateEdit(QDate(2025, 1, 1))
        self.end = QDateEdit(QDate.currentDate().addDays(1))
        for w in (self.start, self.end):
            w.setCalendarPopup(True)
            w.setDisplayFormat("dd MMM yyyy")
            w.dateChanged.connect(self.safe_refresh)
        self.type = QComboBox()
        self.type.addItem("All event types", None)
        for t in queries.event_types(self.ctx.conn):
            self.type.addItem(t["name"], t["code"])
        self.type.currentIndexChanged.connect(self.safe_refresh)
        self.body.addWidget(hbox(QLabel("Generated from"), self.start, QLabel("to"), self.end,
                                 QLabel("Event"), self.type))
        card = Card()
        self.table = DataTable(["Generated", "Event", "Release", "Model", "Data quality",
                                "1h direction", "LONG", "SHORT", "NEUTRAL", "Confidence",
                                "Evaluated horizons", "Correct / scored", "Integrity"])
        self.table.doubleClicked.connect(self._open)
        card.add(self.table, 1)
        self.count = muted("")
        card.add(self.count)
        self.body.addWidget(card, 1)

    def refresh(self) -> None:
        start = self.start.date().toPython().isoformat() + "T00:00:00Z"
        end = (self.end.date().toPython() + timedelta(days=1)).isoformat() + "T00:00:00Z"
        rows = queries.prediction_history(self.ctx.conn, start, end, self.type.currentData())
        out, colors = [], []
        for r in rows:
            ok = r["status"] == "ok"
            intact = verify_prediction(self.ctx.conn, r["id"])
            out.append((local_dt(r["generated_at_utc"]), r["name"], local_dt(r["scheduled_at_utc"]),
                        r["model"], r["data_quality"],
                        r["direction"] if ok else "INSUFFICIENT DATA",
                        pct(r["p_long"]) if ok else DASH, pct(r["p_short"]) if ok else DASH,
                        pct(r["p_neutral"]) if ok else DASH,
                        num(r["confidence"], 0) if ok else DASH, r["evaluated"],
                        f"{r['hits'] or 0} / {r['scored']}" if r["scored"] else DASH,
                        "verified" if intact else "HASH MISMATCH"))
            colors.append((None,) * 5 + (theme.DIRECTION_COLORS.get(r["direction"]),)
                          + (None,) * 6 + (theme.LONG if intact else theme.SHORT,))
        self.table.set_rows(out, keys=[r["id"] for r in rows], colors=colors)
        self.count.setText(f"{len(rows)} predictions. The integrity column re-checks each "
                           "record against the SHA-256 hash stored when it was created.")

    def _open(self) -> None:
        pid = self.table.selected_key()
        if pid is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Prediction record")
        dialog.resize(1100, 800)
        lay = QVBoxLayout(dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        detail = PredictionDetail()
        detail.show_prediction(self.ctx.conn, pid)
        scroll.setWidget(detail)
        lay.addWidget(scroll)
        dialog.exec()
