"""Backtesting: replay a model walk-forward over the stored history, on demand."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QComboBox, QDateEdit, QLabel, QProgressBar, QPushButton

from newsintel.backtest.walkforward import walk_forward
from newsintel.learning import performance, retrain
from newsintel.ml.hybrid import build_model
from newsintel.stats.dataset import load_reaction_frame
from newsintel.stats.model import HORIZONS, known_before
from newsintel.ui import queries
from newsintel.ui.charts import CalibrationChart
from newsintel.ui.fmt import horizon, num, pct
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, DataTable, TileRow, hbox, muted

MODELS = [("Statistical (stat-v1 configuration)", "statistical", retrain.CANDIDATES[0][1]),
          ("Hybrid, ML weight 0.3", "hybrid", retrain.CANDIDATES[1][1]),
          ("Hybrid, ML weight 0.6", "hybrid", retrain.CANDIDATES[2][1])]


def run_backtest(conn, now, kind: str, params: dict, start: pd.Timestamp,
                 type_code: str | None, report) -> dict:
    frame = known_before(load_reaction_frame(conn), pd.Timestamp(now))
    if type_code:
        frame = frame[frame["type_code"] == type_code]
    result = walk_forward(frame, lambda: build_model(kind, params),
                          min_train_rows=retrain.MIN_TRAIN_ROWS, refit_rows=retrain.REFIT_ROWS,
                          start=start, on_progress=report)
    rep = performance.build_report(performance.backtest_frame(result))
    rep["skipped_insufficient"] = result.skipped_insufficient
    rep["events"] = len({r.event_id for r in result.rows})
    return rep


class BacktestingPage(Page):
    title = "Backtesting"
    subtitle = ("Walk-forward replay: each event is forecast with a model trained only on "
                "reactions fully observed before it. No random splits, no future data.")

    def build(self) -> None:
        self.model = QComboBox()
        for label, kind, params in MODELS:
            self.model.addItem(label, (kind, params))
        self.type = QComboBox()
        self.type.addItem("All event types", None)
        for t in queries.event_types(self.ctx.conn):
            self.type.addItem(t["name"], t["code"])
        self.start = QDateEdit(QDate(2025, 1, 1))
        self.start.setCalendarPopup(True)
        self.start.setDisplayFormat("dd MMM yyyy")
        self.run_btn = QPushButton("Run backtest")
        self.run_btn.setObjectName("Primary")
        self.run_btn.clicked.connect(self._run)
        self.body.addWidget(hbox(QLabel("Model"), self.model, QLabel("Events"), self.type,
                                 QLabel("Evaluate from"), self.start, self.run_btn))
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status = muted("Choose a model and press Run. Training always uses all history "
                            "before each evaluated event.")
        self.body.addWidget(self.progress)
        self.body.addWidget(self.status)
        self.tiles = TileRow(["Forecasts scored", "Accuracy", "Directional accuracy",
                              "Brier score", "Brier skill", "Log loss", "Calibration error",
                              "Macro F1"], columns=8)
        self.body.addWidget(self.tiles)
        card = Card("By horizon")
        self.table = DataTable(["Horizon", "Forecasts", "Insufficient data", "Accuracy",
                                "Directional", "Brier", "Brier skill", "Log loss",
                                "Calibration error"])
        self.table.setMinimumHeight(240)
        card.add(self.table)
        self.body.addWidget(card)
        cal = Card("Calibration (top-class probability)")
        self.calibration = CalibrationChart()
        cal.add(self.calibration)
        self.body.addWidget(cal)
        types = Card("By event type")
        self.types = DataTable(["Event type", "Forecasts", "Accuracy", "Directional",
                                "Brier skill", "Calibration error"])
        self.types.setMinimumHeight(240)
        types.add(self.types)
        self.body.addWidget(types)
        self.body.addStretch(1)

    def refresh(self) -> None:
        pass   # results stay until the next run; nothing to reload

    def _run(self) -> None:
        kind, params = self.model.currentData()
        start = pd.Timestamp(self.start.date().toPython(), tz="UTC")
        type_code = self.type.currentData()
        now = self.ctx.now()
        self.run_btn.setEnabled(False)
        self.status.setText("Running…")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.ctx.jobs.submit(
            lambda conn, report: run_backtest(conn, now, kind, params, start, type_code, report),
            self._done, self._failed, self._progress)

    def _progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.status.setText(f"Replaying event {done} of {total}…")

    def _failed(self, message: str) -> None:
        self.run_btn.setEnabled(True)
        self.status.setText(f"Backtest stopped: {message}")

    def _done(self, rep: dict) -> None:
        self.run_btn.setEnabled(True)
        o = rep["overall"]
        self.status.setText(f"Done: {rep['events']} events replayed, {o['n']} forecasts scored, "
                            f"{rep['skipped_insufficient']} horizons returned INSUFFICIENT DATA.")
        t = self.tiles.tiles
        t["Forecasts scored"].set(str(o["n"]))
        t["Accuracy"].set(pct(o.get("accuracy"), 1), f"n={o['n']}")
        t["Directional accuracy"].set(pct(o.get("directional_accuracy"), 1),
                                      f"n={o.get('directional_n', 0)}")
        t["Brier score"].set(num(o.get("brier"), 3), "lower is better")
        t["Brier skill"].set(num(o.get("brier_skill"), 3), "vs base rates")
        t["Log loss"].set(num(o.get("log_loss"), 3))
        t["Calibration error"].set(num(o.get("calibration_error"), 3))
        t["Macro F1"].set(num(o.get("macro_f1"), 3))
        rows = []
        for h in HORIZONS:
            m = rep["by_horizon"].get(str(h))
            if not m:
                rows.append((horizon(h), 0, "", "", "", "", "", "", ""))
                continue
            rows.append((horizon(h), m["n"], m["insufficient_data"], pct(m.get("accuracy"), 1),
                         pct(m.get("directional_accuracy"), 1), num(m.get("brier"), 3),
                         num(m.get("brier_skill"), 3), num(m.get("log_loss"), 3),
                         num(m.get("calibration_error"), 3)))
        self.table.set_rows(rows)
        self.calibration.set_bins(o.get("calibration", []))
        self.types.set_rows([(k, m["n"], pct(m.get("accuracy"), 1),
                              pct(m.get("directional_accuracy"), 1), num(m.get("brier_skill"), 3),
                              num(m.get("calibration_error"), 3))
                             for k, m in sorted(rep["by_event_type"].items(),
                                                key=lambda kv: -kv[1]["n"])])


