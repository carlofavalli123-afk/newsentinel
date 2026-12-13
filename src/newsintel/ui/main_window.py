"""Main window: navigation, the eleven sections, in-app refresh and clean shutdown."""

from __future__ import annotations

import logging

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QProgressBar,
    QStackedWidget,
    QSystemTrayIcon,
    QWidget,
)

from newsintel import __version__
from newsintel.sync.engine import Progress
from newsintel.ui import queries
from newsintel.ui.context import AppContext
from newsintel.ui.fmt import local_dt
from newsintel.ui.icon import app_icon
from newsintel.ui.notifier import Notifier
from newsintel.ui.pages.backtesting import BacktestingPage
from newsintel.ui.pages.calendar_page import CalendarPage
from newsintel.ui.pages.dashboard import DashboardPage
from newsintel.ui.pages.historical import HistoricalPage
from newsintel.ui.pages.history import HistoryPage
from newsintel.ui.pages.learning_page import LearningPage
from newsintel.ui.pages.market import MarketPage
from newsintel.ui.pages.notifications_page import NotificationsPage
from newsintel.ui.pages.performance_page import PerformancePage
from newsintel.ui.pages.predictions import PredictionsPage
from newsintel.ui.pages.settings_page import SettingsPage

log = logging.getLogger(__name__)

SECTIONS = [
    ("Dashboard", DashboardPage), ("Economic Calendar", CalendarPage),
    ("AI Predictions", PredictionsPage), ("Market Context", MarketPage),
    ("Historical News", HistoricalPage), ("Backtesting", BacktestingPage),
    ("Model Performance", PerformancePage), ("Prediction History", HistoryPage),
    ("Self-Learning Monitor", LearningPage), ("Notifications", NotificationsPage),
    ("Settings", SettingsPage),
]
NOTIFICATIONS_INDEX = 9


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(f"NEWSINTEL {__version__} · XAUUSD economic news intelligence")
        self.setWindowIcon(app_icon())
        self.resize(1440, 900)
        central = QWidget()
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setFixedWidth(220)
        self.stack = QStackedWidget()
        self.pages = []
        for name, cls in SECTIONS:
            self.nav.addItem(name)
            page = cls(ctx)
            self.pages.append(page)
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        row.addWidget(self.nav)
        row.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.sync_label = QLabel("")
        self.sync_bar = QProgressBar()
        self.sync_bar.setRange(0, 1000)
        self.sync_bar.setFixedWidth(220)
        self.sync_bar.hide()
        self.statusBar().addWidget(self.sync_label, 1)
        self.statusBar().addPermanentWidget(self.sync_bar)

        self.tray = QSystemTrayIcon(app_icon(), self) if QSystemTrayIcon.isSystemTrayAvailable() \
            else None
        if self.tray is not None:
            self.tray.setToolTip("NEWSINTEL")
            self.tray.activated.connect(lambda _reason: (self.showNormal(), self.activateWindow()))
            self.tray.show()
        self.notifier = Notifier(ctx, self.tray)
        self.notifier.delivered.connect(lambda _n: self._update_badge())
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self._periodic_sync)
        if ctx.sync is not None:
            ctx.sync.started.connect(self._sync_started)
            ctx.sync.progress.connect(self._sync_progress)
            ctx.sync.finished.connect(self._sync_finished)
        self.apply_settings()
        self._update_status_text()
        self._update_badge()
        self.notifier.start()
        self.nav.setCurrentRow(0)
        self._closing = False

    # ---------------------------------------------------------------- settings and status
    def apply_settings(self) -> None:
        minutes = self.ctx.settings.refresh_minutes
        if minutes > 0:
            self.refresh_timer.start(minutes * 60_000)
        else:
            self.refresh_timer.stop()

    def _update_status_text(self) -> None:
        status = queries.sync_status(self.ctx.conn)
        last = status["last_success"]
        failed = len(status["failed"])
        text = f"Last successful synchronisation: {local_dt(last) if last else 'never'}"
        if failed:
            text += f" · {failed} source{'s' if failed > 1 else ''} failed in the last run"
        self.sync_label.setText(text)

    def _update_badge(self) -> None:
        unread = queries.unread_notifications(self.ctx.conn)
        item = self.nav.item(NOTIFICATIONS_INDEX)
        item.setText(f"Notifications ({unread})" if unread else "Notifications")

    # ---------------------------------------------------------------- in-app synchronisation
    def _periodic_sync(self) -> None:
        if self.ctx.sync is not None and not self.ctx.sync.running:
            self.ctx.sync.start(include_database=False)

    def _sync_started(self) -> None:
        self.sync_bar.setValue(0)
        self.sync_bar.show()
        self.sync_label.setText("Synchronising…")

    def _sync_progress(self, p: Progress) -> None:
        self.sync_bar.setValue(int(round(p.fraction * 1000)))
        if p.current_label:
            self.sync_label.setText(p.current_label)

    def _sync_finished(self, _p: Progress | None) -> None:
        if self._closing:
            return
        self.sync_bar.hide()
        self._update_status_text()
        self.notifier.check()
        self._update_badge()
        page = self.stack.currentWidget()
        if hasattr(page, "safe_refresh"):
            page.safe_refresh()

    # ---------------------------------------------------------------- shutdown
    def closeEvent(self, event) -> None:  # noqa: N802
        """Stop every timer and background job before exiting: nothing keeps running."""
        self._closing = True
        self.notifier.stop()
        self.refresh_timer.stop()
        self.hide()
        if self.ctx.sync is not None and self.ctx.sync.running:
            self.ctx.sync.cancel()
            self.ctx.sync.wait(180_000)
        self.ctx.jobs.shutdown()
        if self.tray is not None:
            self.tray.hide()
        event.accept()
