"""Charts built on pyqtgraph, styled to match the theme."""

from __future__ import annotations

from collections.abc import Sequence

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from newsintel.ui import theme

pg.setConfigOptions(antialias=True, background=theme.PANEL, foreground=theme.MUTED)


class LineChart(pg.PlotWidget):
    """Time series with a date axis (x values are UNIX seconds)."""

    def __init__(self, parent: QWidget | None = None, y_label: str = "") -> None:
        super().__init__(parent=parent, axisItems={"bottom": pg.DateAxisItem()})
        self.showGrid(x=True, y=True, alpha=0.15)
        self.setMinimumHeight(220)
        if y_label:
            self.setLabel("left", y_label)
        self.addLegend(offset=(10, 10))
        self._lines: list = []

    def clear_all(self) -> None:
        self.clear()
        self._lines = []

    def add_series(self, xs: Sequence[float], ys: Sequence[float], name: str,
                   color: str = theme.ACCENT, width: float = 1.6) -> None:
        self._lines.append(self.plot(list(xs), list(ys), name=name,
                                     pen=pg.mkPen(color, width=width)))

    def add_level(self, y: float, color: str, label: str = "") -> None:
        pen = pg.mkPen(color, width=1, style=Qt.DashLine)
        line = pg.InfiniteLine(pos=y, angle=0, pen=pen, label=label,
                               labelOpts={"color": color, "position": 0.02})
        self.addItem(line)


class BarChart(pg.PlotWidget):
    """Grouped bars with categorical x labels."""

    def __init__(self, parent: QWidget | None = None, y_label: str = "") -> None:
        super().__init__(parent=parent)
        self.showGrid(x=False, y=True, alpha=0.15)
        self.setMinimumHeight(220)
        if y_label:
            self.setLabel("left", y_label)
        self.getPlotItem().getViewBox().setMouseEnabled(x=False, y=False)

    def set_bars(self, labels: Sequence[str], series: dict[str, Sequence[float | None]],
                 colors: dict[str, str], stacked: bool = False) -> None:
        self.clear()
        n = max(1, len(series))
        width = 0.8 if stacked else 0.8 / n
        bottoms = [0.0] * len(labels)
        for i, (name, values) in enumerate(series.items()):
            xs, hs, ys0 = [], [], []
            for j, v in enumerate(values):
                if v is None:
                    continue
                xs.append(j if stacked else j - 0.4 + width * (i + 0.5))
                hs.append(v)
                ys0.append(bottoms[j] if stacked else 0.0)
                if stacked:
                    bottoms[j] += v
            if xs:
                self.addItem(pg.BarGraphItem(x=xs, height=hs, y0=ys0, width=width,
                                             brush=colors.get(name, theme.ACCENT), name=name))
        self.getAxis("bottom").setTicks([list(enumerate(labels))])
        if stacked:
            self.setYRange(0, 1)


class CalibrationChart(pg.PlotWidget):
    """Mean predicted probability against observed frequency, with the diagonal."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent=parent)
        self.showGrid(x=True, y=True, alpha=0.15)
        self.setMinimumHeight(220)
        self.setLabel("bottom", "Predicted probability")
        self.setLabel("left", "Observed frequency")
        self.setXRange(0, 1)
        self.setYRange(0, 1)
        self.getPlotItem().getViewBox().setMouseEnabled(x=False, y=False)

    def set_bins(self, bins: Sequence[dict]) -> None:
        self.clear()
        self.plot([0, 1], [0, 1], pen=pg.mkPen(theme.MUTED, width=1, style=Qt.DashLine))
        pts = [(b["mean_predicted"], b["observed_rate"], b["count"]) for b in bins
               if b.get("count")]
        if not pts:
            return
        self.plot([p[0] for p in pts], [p[1] for p in pts], pen=pg.mkPen(theme.ACCENT, width=2),
                  symbol="o", symbolBrush=theme.ACCENT, symbolSize=8)
        for x, y, n in pts:
            text = pg.TextItem(f"n={n}", color=theme.MUTED, anchor=(0, 1))
            text.setPos(x, y)
            self.addItem(text)
