"""Notifications: everything NEWSINTEL announced while it was open."""

from __future__ import annotations

from PySide6.QtWidgets import QPushButton

from newsintel.notify.rules import mark_all_read
from newsintel.ui import queries, theme
from newsintel.ui.fmt import local_dt
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, DataTable, hbox, muted

KIND_LABELS = {
    "event_alert": "Upcoming event", "prediction_new": "New prediction",
    "prediction_changed": "Prediction changed", "actual": "New data",
    "evaluation": "Evaluation", "model_promoted": "New model", "performance": "Performance",
    "sync_failed": "Update failed",
}


class NotificationsPage(Page):
    title = "Notifications"
    subtitle = ("Alerts 30, 15 and 5 minutes before releases, new and changed predictions, "
                "new data, evaluations, model changes and failed updates. They are produced "
                "only while NEWSINTEL is open.")
    scrollable = False

    def build(self) -> None:
        self.read_btn = QPushButton("Mark all as read")
        self.read_btn.clicked.connect(self._mark_read)
        self.body.addWidget(hbox(self.read_btn))
        card = Card()
        self.table = DataTable(["Time", "Type", "Title", "Details", "Read"])
        card.add(self.table, 1)
        self.count = muted("")
        card.add(self.count)
        self.body.addWidget(card, 1)

    def refresh(self) -> None:
        rows = queries.notifications(self.ctx.conn)
        self.table.set_rows(
            [(local_dt(r["created_at_utc"]), KIND_LABELS.get(r["kind"], r["kind"]), r["title"],
              r["body"], "yes" if r["read_at_utc"] else "new") for r in rows],
            keys=[r["id"] for r in rows],
            colors=[(None, theme.SHORT if r["kind"] == "sync_failed" else None, None, None,
                     theme.ACCENT if not r["read_at_utc"] else theme.MUTED) for r in rows],
            tooltips=[(None, None, None, r["body"]) for r in rows])
        unread = queries.unread_notifications(self.ctx.conn)
        self.count.setText(f"{len(rows)} shown, {unread} unread.")
        self.read_btn.setEnabled(unread > 0)

    def _mark_read(self) -> None:
        mark_all_read(self.ctx.conn)
        self.safe_refresh()
