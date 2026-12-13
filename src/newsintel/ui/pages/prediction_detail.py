"""Full view of one stored prediction: probabilities, volatility, reasons, contrarian checks."""

from __future__ import annotations

from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from newsintel.ui import queries, theme
from newsintel.ui.charts import BarChart
from newsintel.ui.fmt import DASH, horizon, local_dt, num, pct, signed
from newsintel.ui.widgets import Card, DataTable, ProbabilityBar, muted


class PredictionDetail(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.header = QLabel("Select a prediction")
        self.header.setObjectName("PageTitle")
        self.meta = muted("")
        lay.addWidget(self.header)
        lay.addWidget(self.meta)
        bars_card = Card("Directional probabilities by horizon")
        grid = QGridLayout()
        self.bars: dict[int, ProbabilityBar] = {}
        for i, h in enumerate((5, 15, 30, 60, 120, 240)):
            grid.addWidget(QLabel(horizon(h)), i, 0)
            self.bars[h] = ProbabilityBar()
            grid.addWidget(self.bars[h], i, 1)
        holder = QWidget()
        holder.setLayout(grid)
        bars_card.add(holder)
        bars_card.add(muted("Green LONG · grey NEUTRAL · red SHORT. Probability is not "
                            "confidence: see the confidence column."))
        lay.addWidget(bars_card)
        table_card = Card("Forecast and volatility")
        self.table = DataTable(["Horizon", "Direction", "LONG", "SHORT", "NEUTRAL",
                                "Confidence", "Comparable events", "Expected move",
                                "Expected move %", "Expected range", "Large spike",
                                "Reversal", "Continuation", "Note"])
        self.table.setMinimumHeight(230)
        table_card.add(self.table)
        self.chart = BarChart(y_label="Probability")
        table_card.add(self.chart)
        lay.addWidget(table_card)
        self.reasons = muted("")
        self.risks = muted("")
        self.contrarian = muted("")
        self.evaluation = DataTable(["Horizon", "Actual direction", "Move (USD)", "Move %",
                                     "Max favourable", "Max adverse", "Result"])
        self.evaluation.setMinimumHeight(200)
        for title, widget in (("Main reasons", self.reasons),
                              ("What could invalidate it", self.risks),
                              ("Contrarian detector", self.contrarian),
                              ("Evaluation after the release", self.evaluation)):
            card = Card(title)
            card.add(widget)
            lay.addWidget(card)

    def show_prediction(self, conn, prediction_id: int | None) -> None:
        data = queries.prediction(conn, prediction_id) if prediction_id else None
        if data is None:
            self.header.setText("Select a prediction")
            self.meta.setText("")
            self.table.set_rows([])
            for bar in self.bars.values():
                bar.set_probabilities(None)
            return
        exp = data["explanation"]
        self.header.setText(f"{data['name']} · {local_dt(data['scheduled_at_utc'])}")
        duration = exp.get("expected_reaction_minutes")
        self.meta.setText(
            f"Generated {local_dt(data['generated_at_utc'])} with model {data['model']} · data "
            f"quality {data['data_quality']} · version {data['versions']} for this event · "
            f"expected reaction duration {horizon(duration) if duration else DASH} · "
            f"record hash {data['content_hash'][:12]}…")
        rows, colors, labels = [], [], []
        series = {"LONG": [], "NEUTRAL": [], "SHORT": []}
        for h in data["horizons"]:
            ok = h["status"] == "ok"
            probs = ({"LONG": h["p_long"], "NEUTRAL": h["p_neutral"], "SHORT": h["p_short"]}
                     if ok else None)
            self.bars[h["horizon_minutes"]].set_probabilities(probs)
            labels.append(horizon(h["horizon_minutes"]))
            for k in series:
                series[k].append(probs[k] if probs else None)
            rows.append((horizon(h["horizon_minutes"]),
                         h["direction"] if ok else "INSUFFICIENT DATA",
                         pct(h["p_long"]), pct(h["p_short"]), pct(h["p_neutral"]),
                         num(h["confidence"], 0), h["sample_size"],
                         signed(h["expected_move_usd"], 2, " $"),
                         num(h["expected_move_pct"], 3, "%"), num(h["expected_range_usd"], 2, " $"),
                         pct(h["p_large_spike"]), pct(h["p_reversal"]),
                         pct(h["p_continuation"]), h["insufficient_reason"] or ""))
            colors.append((None, theme.DIRECTION_COLORS.get(h["direction"], theme.MUTED)))
        self.table.set_rows(rows, colors=colors)
        self.chart.set_bars(labels, series, theme.DIRECTION_COLORS, stacked=True)
        self.reasons.setText("\n".join(f"• {r}" for r in exp.get("reasons", [])) or DASH)
        risks = exp.get("invalidation", []) + [f"Data limitation: {x}"
                                               for x in exp.get("context_limitations", [])]
        self.risks.setText("\n".join(f"• {r}" for r in risks) or DASH)
        con = exp.get("contrarian")
        if con:
            lines = [con["conclusion"]]
            for e in con.get("evidence", []):
                n = f" (n={e['n']})" if e.get("n") is not None else ""
                mark = "⚠" if e["supports_contrarian"] else "·"
                kind = "history" if e["historical"] else "context"
                lines.append(f"{mark} [{kind}] {e['finding']}{n}")
            self.contrarian.setText("\n".join(lines))
        else:
            self.contrarian.setText("Not available for this prediction.")
        ev_rows, ev_colors = [], []
        for e in data["evaluations"]:
            result = {1: "correct", 0: "wrong"}.get(e["hit"], "not scored (insufficient data)")
            ev_rows.append((horizon(e["horizon_minutes"]), e["actual_direction"],
                            signed(e["move_usd"]), num(e["move_pct"], 3, "%"),
                            num(e["max_favourable_usd"]), num(e["max_adverse_usd"]), result))
            ev_colors.append((None, theme.DIRECTION_COLORS.get(e["actual_direction"]), None, None,
                              None, None, {1: theme.LONG, 0: theme.SHORT}.get(e["hit"])))
        self.evaluation.set_rows(ev_rows, colors=ev_colors)
        if not ev_rows:
            self.evaluation.set_rows([("—", "Not evaluated yet: the horizon has not closed or "
                                       "the reaction is not measured.", "", "", "", "", "")])
