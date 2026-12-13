"""Model Performance: the measured record, by horizon, event, regime and model, plus the
leaderboard. Every figure shows how many forecasts support it."""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QComboBox, QDateEdit, QLabel, QTabWidget, QVBoxLayout, QWidget

from newsintel.intel import leaderboard
from newsintel.intel._stats import z_two_proportions
from newsintel.learning import performance
from newsintel.stats.metrics import CLASSES
from newsintel.ui import queries, theme
from newsintel.ui.charts import CalibrationChart, LineChart
from newsintel.ui.fmt import DASH, horizon, num, pct
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, DataTable, TileRow, hbox, muted

TREND_WINDOW = timedelta(days=90)


def trend_verdict(frame: pd.DataFrame, now) -> str:
    """Is live accuracy over the last 90 days significantly different from before?"""
    ok = frame[frame["status"] == "ok"].copy()
    if ok.empty:
        return "No evaluated forecasts yet."
    probs = ok[["p_long", "p_short", "p_neutral"]].to_numpy()
    predicted = [CLASSES[i] for i in probs.argmax(axis=1)]   # CLASSES order: LONG SHORT NEUTRAL
    ok["hit"] = [p == o for p, o in zip(predicted, ok["outcome"], strict=True)]
    cut = pd.Timestamp(now) - TREND_WINDOW
    recent, before = ok[ok["release_utc"] >= cut], ok[ok["release_utc"] < cut]
    if len(recent) < 30 or len(before) < 30:
        return (f"Not enough forecasts to judge the trend ({len(recent)} in the last 90 days, "
                f"{len(before)} before; 30 of each are needed).")
    z = z_two_proportions(int(recent["hit"].sum()), len(recent), int(before["hit"].sum()),
                          len(before))
    r, b = recent["hit"].mean(), before["hit"].mean()
    if z is not None and z > 2:
        word = "improving"
    elif z is not None and z < -2:
        word = "deteriorating"
    else:
        word = "no significant change"
    return (f"Trend: {word}. Accuracy {r:.1%} over the last 90 days (n={len(recent)}) against "
            f"{b:.1%} before (n={len(before)}).")


def metric_rows(groups: dict, label=lambda k: k) -> list[tuple]:
    return [(label(k), m["n"], m.get("insufficient_data", 0), pct(m.get("accuracy"), 1),
             pct(m.get("directional_accuracy"), 1), num(m.get("brier"), 3),
             num(m.get("brier_skill"), 3), num(m.get("log_loss"), 3),
             num(m.get("calibration_error"), 3)) for k, m in groups.items()]


HEADERS = ["Group", "Forecasts", "Insufficient", "Accuracy", "Directional", "Brier",
           "Brier skill", "Log loss", "Calibration error"]


class PerformancePage(Page):
    title = "Model Performance"
    subtitle = ("Live: predictions stored before the release and evaluated after it. "
                "Backtest: walk-forward replay of the active model at the last assessment.")

    def build(self) -> None:
        self.source = QComboBox()
        self.source.addItem("Live predictions", "live")
        self.source.addItem("Backtest of the active model", "backtest")
        self.source.currentIndexChanged.connect(self.safe_refresh)
        self.body.addWidget(hbox(QLabel("Source"), self.source))
        tabs = QTabWidget()
        self.body.addWidget(tabs)
        perf = QWidget()
        lay = QVBoxLayout(perf)
        self.tiles = TileRow(["Forecasts", "Accuracy", "Directional accuracy", "Brier score",
                              "Brier skill", "Log loss", "Macro F1", "Calibration error"],
                             columns=8)
        lay.addWidget(self.tiles)
        self.trend = muted("")
        lay.addWidget(self.trend)
        over = Card("Accuracy over time (by month of release)")
        self.chart = LineChart(y_label="Accuracy")
        over.add(self.chart)
        lay.addWidget(over)
        cal = Card("Calibration: do 70% calls come true about 70% of the time?")
        self.calibration = CalibrationChart()
        cal.add(self.calibration)
        lay.addWidget(cal)
        self.class_table = DataTable(["Class", "Precision", "Recall", "F1", "Support"])
        self.tables = {}
        for key, title in (("by_horizon", "By timeframe"), ("by_event_type", "By event"),
                           ("by_volatility", "By volatility regime"),
                           ("by_model", "By model version")):
            card = Card(title)
            table = DataTable(HEADERS)
            table.setMinimumHeight(200)
            card.add(table)
            lay.addWidget(card)
            self.tables[key] = table
        cls = Card("Precision, recall and F1 by class")
        self.class_table.setMinimumHeight(150)
        cls.add(self.class_table)
        lay.addWidget(cls)
        tabs.addTab(perf, "Performance")
        board = QWidget()
        blay = QVBoxLayout(board)
        self.lb_start = QDateEdit(QDate(2025, 1, 1))
        self.lb_end = QDateEdit(QDate.currentDate().addDays(1))
        for w in (self.lb_start, self.lb_end):
            w.setCalendarPopup(True)
            w.setDisplayFormat("dd MMM yyyy")
            w.dateChanged.connect(self._render_board)
        self.lb_type = QComboBox()
        self.lb_type.addItem("All event types", None)
        for t in queries.event_types(self.ctx.conn):
            self.lb_type.addItem(t["name"], t["code"])
        self.lb_type.currentIndexChanged.connect(self._render_board)
        blay.addWidget(hbox(QLabel("From"), self.lb_start, QLabel("to"), self.lb_end,
                            QLabel("Event"), self.lb_type))
        blay.addWidget(muted(f"Groups with fewer than {leaderboard.MIN_RANK_N} scored forecasts "
                             "are listed but never ranked. Rank = lower bound of the 95% "
                             "interval of accuracy."))
        self.boards = {}
        for dim, title in (("category", "Event categories"), ("event_type", "Event types"),
                           ("horizon", "Timeframes"), ("model", "Model versions")):
            card = Card(title)
            table = DataTable(["Rank", "Group", "Forecasts", "Accuracy", "Lower 95%",
                               "Directional", "Brier skill", "Calibration error",
                               "Mean confidence"])
            table.setMinimumHeight(200)
            card.add(table)
            blay.addWidget(card)
            self.boards[dim] = table
        self.worst = DataTable(["Group", "Dimension", "Forecasts", "Accuracy", "Lower 95%"])
        wcard = Card("Worst-performing (ranked groups only)")
        self.worst.setMinimumHeight(180)
        wcard.add(self.worst)
        blay.addWidget(wcard)
        tabs.addTab(board, "Leaderboard")
        self.live = None

    def refresh(self) -> None:
        conn = self.ctx.conn
        self.live = performance.live_frame(conn)
        scope = self.source.currentData()
        if scope == "live":
            report = performance.build_report(self.live)
            self.trend.setText(trend_verdict(self.live, self.ctx.now()))
        else:
            active = conn.execute("SELECT id FROM model_versions WHERE status='active'"
                                  ).fetchone()
            report = performance.latest_snapshot(conn, "backtest", active[0] if active else None)
            self.trend.setText("" if report else "No backtest yet: the first retraining "
                               "assessment runs once enough events have been measured.")
            report = report or performance.build_report(self.live.iloc[0:0])
        o = report["overall"]
        t = self.tiles.tiles
        t["Forecasts"].set(str(o.get("n", 0)), f"{o.get('insufficient_data', 0)} insufficient")
        t["Accuracy"].set(pct(o.get("accuracy"), 1), f"n={o.get('n', 0)}")
        t["Directional accuracy"].set(pct(o.get("directional_accuracy"), 1),
                                      f"n={o.get('directional_n', 0)}")
        t["Brier score"].set(num(o.get("brier"), 3), "lower is better")
        t["Brier skill"].set(num(o.get("brier_skill"), 3), "vs base rates")
        t["Log loss"].set(num(o.get("log_loss"), 3))
        t["Macro F1"].set(num(o.get("macro_f1"), 3))
        t["Calibration error"].set(num(o.get("calibration_error"), 3))
        self.calibration.set_bins(o.get("calibration", []))
        for key, table in self.tables.items():
            groups = report.get(key, {})
            if key == "by_horizon":
                groups = dict(sorted(groups.items(), key=lambda kv: int(kv[0])))
                table.set_rows(metric_rows(groups, lambda k: horizon(int(k))))
            else:
                table.set_rows(metric_rows(groups))
        self.class_table.set_rows([(c, num(s.get("precision"), 3), num(s.get("recall"), 3),
                                    num(s.get("f1"), 3), s.get("support"))
                                   for c, s in (o.get("per_class") or {}).items()])
        self.chart.clear_all()
        months = report.get("by_month", {})
        xs, ys = [], []
        for month, m in sorted(months.items()):
            if m.get("accuracy") is None:
                continue
            xs.append(pd.Timestamp(month + "-15", tz="UTC").timestamp())
            ys.append(m["accuracy"])
        if xs:
            self.chart.add_series(xs, ys, "Monthly accuracy")
        self._render_board()

    def _render_board(self) -> None:
        if self.live is None:
            return
        start = pd.Timestamp(self.lb_start.date().toPython(), tz="UTC")
        end = pd.Timestamp(self.lb_end.date().toPython(), tz="UTC")
        type_code = self.lb_type.currentData()
        boards = leaderboard.leaderboard(self.live, start=start, end=end,
                                         type_codes=[type_code] if type_code else None)
        worst = []
        for dim, table in self.boards.items():
            board = boards[dim]
            label = (lambda k: horizon(int(k))) if dim == "horizon" else (lambda k: k)
            rows, colors = [], []
            for i, e in enumerate(board.ranked, start=1):
                rows.append((i, label(e.key), e.n, pct(e.accuracy, 1),
                             pct(e.accuracy_lower_95, 1), pct(e.directional_accuracy, 1),
                             num(e.brier_skill, 3), num(e.calibration_error, 3),
                             num(e.mean_confidence, 0)))
                colors.append((theme.ACCENT if i == 1 else None,))
            for e in board.insufficient:
                rows.append(("not ranked", label(e.key), e.n, pct(e.accuracy, 1), DASH, DASH,
                             DASH, DASH, num(e.mean_confidence, 0)))
                colors.append((theme.MUTED,))
            table.set_rows(rows, colors=colors)
            worst += [(label(e.key), dim, e.n, pct(e.accuracy, 1), pct(e.accuracy_lower_95, 1))
                      for e in board.worst[:3]]
        self.worst.set_rows(worst)
