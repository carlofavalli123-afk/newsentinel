"""The application icon, drawn in code so no binary asset is needed in the repository."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

from newsintel.ui import theme


def app_pixmap(size: int = 256) -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(theme.BG))
    p.setPen(QColor(theme.ACCENT))
    r = QRectF(size * 0.04, size * 0.04, size * 0.92, size * 0.92)
    p.drawRoundedRect(r, size * 0.18, size * 0.18)
    font = QFont("Segoe UI", int(size * 0.5))
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor(theme.ACCENT))
    p.drawText(r, Qt.AlignCenter, "N")
    p.end()
    return pix


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(app_pixmap(size))
    return icon
