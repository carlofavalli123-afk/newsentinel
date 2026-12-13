"""Desktop notifications, checked by a timer that exists only while the window is open."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QSystemTrayIcon

from newsintel.notify import rules
from newsintel.ui.context import AppContext

log = logging.getLogger(__name__)
CHECK_MS = 30_000


class Notifier(QObject):
    delivered = Signal(int)      # number of new notifications

    def __init__(self, ctx: AppContext, tray: QSystemTrayIcon | None) -> None:
        super().__init__()
        self.ctx = ctx
        self.tray = tray
        self.timer = QTimer(self)
        self.timer.setInterval(CHECK_MS)
        self.timer.timeout.connect(self.check)

    def start(self) -> None:
        self.timer.start()
        self.check()

    def stop(self) -> None:
        self.timer.stop()

    def check(self) -> list[rules.Notification]:
        s = self.ctx.settings
        try:
            fresh = rules.collect(self.ctx.conn, self.ctx.now(), s.alert_minutes)
        except Exception:
            log.exception("notification check failed")
            return []
        if fresh and s.notifications_enabled and self.tray is not None \
                and QSystemTrayIcon.supportsMessages():
            # Show the most important first; several at once are summarised.
            first = sorted(fresh, key=lambda n: n.kind != "event_alert")[0]
            extra = f"\n(+{len(fresh) - 1} more in Notifications)" if len(fresh) > 1 else ""
            icon = (QSystemTrayIcon.Warning if first.kind == "sync_failed"
                    else QSystemTrayIcon.Information)
            self.tray.showMessage(first.title, first.body + extra, icon, 15_000)
        if fresh:
            self.delivered.emit(len(fresh))
        return fresh
