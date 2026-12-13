"""Reusable widgets: cards, stat tiles, tables and the probability bar."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from newsintel.ui import theme
from newsintel.ui.fmt import DASH


class Card(QFrame):
    """A titled panel."""

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(14, 12, 14, 12)
        self.layout_.setSpacing(8)
        if title:
            label = QLabel(title.upper())
            label.setObjectName("CardTitle")
            self.layout_.addWidget(label)

    def add(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self.layout_.addWidget(widget, stretch)
        return widget


class StatTile(QFrame):
    def __init__(self, caption: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        self.caption = QLabel(caption)
        self.caption.setObjectName("TileCaption")
        self.value = QLabel(DASH)
        self.value.setObjectName("TileValue")
        self.detail = QLabel("")
        self.detail.setObjectName("TileCaption")
        self.detail.setWordWrap(True)
        for w in (self.caption, self.value, self.detail):
            lay.addWidget(w)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set(self, value: str, detail: str = "", color: str | None = None) -> None:
        self.value.setText(value)
        self.value.setStyleSheet(f"color: {color};" if color else "")
        self.detail.setText(detail)


class TileRow(QWidget):
    def __init__(self, captions: Sequence[str], columns: int = 0,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        columns = columns or len(captions)
        self.tiles: dict[str, StatTile] = {}
        for i, caption in enumerate(captions):
            tile = StatTile(caption)
            self.tiles[caption] = tile
            grid.addWidget(tile, i // columns, i % columns)


class DataTable(QTableWidget):
    """Read-only table filled from plain rows. Cells may carry a colour and a tooltip."""

    def __init__(self, headers: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(list(headers))
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.horizontalHeader().setStretchLastSection(True)
        self.setWordWrap(False)
        self.row_keys: list = []

    def set_rows(self, rows: Sequence[Sequence], keys: Sequence | None = None,
                 colors: Sequence[Sequence[str | None]] | None = None,
                 tooltips: Sequence[Sequence[str | None]] | None = None) -> None:
        self.setSortingEnabled(False)
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                item = QTableWidgetItem(DASH if value is None else str(value))
                if colors and colors[r] and c < len(colors[r]) and colors[r][c]:
                    item.setForeground(QBrush(QColor(colors[r][c])))
                if tooltips and tooltips[r] and c < len(tooltips[r]) and tooltips[r][c]:
                    item.setToolTip(tooltips[r][c])
                self.setItem(r, c, item)
        self.row_keys = list(keys) if keys is not None else list(range(len(rows)))

    def selected_key(self):
        rows = self.selectionModel().selectedRows()
        if not rows:
            return None
        return self.row_keys[rows[0].row()]

    def cell_text(self, row: int, column: int) -> str:
        item = self.item(row, column)
        return item.text() if item else ""


class ProbabilityBar(QWidget):
    """Horizontal LONG / NEUTRAL / SHORT bar. Shows INSUFFICIENT DATA when there is none."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.probs: dict[str, float] | None = None
        self.setMinimumHeight(22)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_probabilities(self, probs: dict[str, float] | None) -> None:
        self.probs = probs
        self.setToolTip("" if not probs else
                        "  ".join(f"{k} {v:.0%}" for k, v in probs.items()))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0, 2, 0, -2)
        if not self.probs:
            p.setPen(QColor(theme.MUTED))
            p.drawText(rect, Qt.AlignCenter, "INSUFFICIENT DATA")
            return
        x = rect.left()
        for key in ("LONG", "NEUTRAL", "SHORT"):
            w = rect.width() * self.probs.get(key, 0.0)
            if w <= 0:
                continue
            seg = QRectF(x, rect.top(), w, rect.height())
            p.fillRect(seg, QColor(theme.DIRECTION_COLORS[key]))
            if w > 34:
                p.setPen(QColor("#0b0e14"))
                p.drawText(seg, Qt.AlignCenter, f"{self.probs[key]:.0%}")
            x += w


def hbox(*widgets: QWidget, stretch_last: bool = False) -> QWidget:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    for w in widgets:
        lay.addWidget(w)
    if not stretch_last:
        lay.addStretch(1)
    return box


def muted(text: str, wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(wrap)
    return label


def page_title(text: str, subtitle: str = "") -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 4)
    lay.setSpacing(2)
    title = QLabel(text)
    title.setObjectName("PageTitle")
    lay.addWidget(title)
    if subtitle:
        lay.addWidget(muted(subtitle))
    return box
