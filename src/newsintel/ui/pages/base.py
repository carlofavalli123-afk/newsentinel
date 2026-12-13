"""Base class of every section: a scrollable page that refreshes when shown."""

from __future__ import annotations

import logging

from PySide6.QtWidgets import QLabel, QScrollArea, QVBoxLayout, QWidget

from newsintel.ui import theme
from newsintel.ui.context import AppContext
from newsintel.ui.widgets import page_title

log = logging.getLogger(__name__)


class Page(QWidget):
    title = ""
    subtitle = ""
    scrollable = True

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(24, 20, 24, 20)
        self.body.setSpacing(14)
        self.body.addWidget(page_title(self.title, self.subtitle))
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {theme.SHORT};")
        self.error.setWordWrap(True)
        self.error.hide()
        self.body.addWidget(self.error)
        if self.scrollable:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(inner)
            outer.addWidget(scroll)
        else:
            outer.addWidget(inner)
        self.build()

    def build(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def refresh(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def safe_refresh(self) -> None:
        """Refresh, showing (not hiding) any error on the page."""
        try:
            self.refresh()
        except Exception as exc:
            log.exception("refresh of %s failed", self.title)
            self.show_error(f"Could not load this section: {type(exc).__name__}: {exc}")
        else:
            self.error.hide()

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.safe_refresh()
