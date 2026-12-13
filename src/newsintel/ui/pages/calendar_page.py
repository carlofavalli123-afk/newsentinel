"""Economic calendar with date, importance and category filters."""

from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QCheckBox, QComboBox, QDateEdit, QLabel

from newsintel.ui import queries, theme
from newsintel.ui.fmt import local_date, local_dt, num
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, DataTable, hbox, muted


def _qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


class CalendarPage(Page):
    title = "Economic Calendar"
    subtitle = ("US releases that can move gold. Times are shown in your local time zone; "
                "forecast is the consensus captured before release (none for older history).")
    scrollable = False

    def build(self) -> None:
        today = date.today()
        self.start = QDateEdit(_qdate(today - timedelta(days=7)))
        self.end = QDateEdit(_qdate(today + timedelta(days=14)))
        for w in (self.start, self.end):
            w.setCalendarPopup(True)
            w.setDisplayFormat("dd MMM yyyy")
            w.dateChanged.connect(self.safe_refresh)
        self.importance = {k: QCheckBox(k.capitalize()) for k in ("high", "medium", "low")}
        for box in self.importance.values():
            box.setChecked(True)
            box.toggled.connect(self.safe_refresh)
        self.category = QComboBox()
        self.category.addItem("All categories", None)
        for c in queries.categories(self.ctx.conn):
            self.category.addItem(c.capitalize(), c)
        self.category.currentIndexChanged.connect(self.safe_refresh)
        self.body.addWidget(hbox(QLabel("From"), self.start, QLabel("to"), self.end,
                                 *self.importance.values(), self.category))
        card = Card()
        self.table = DataTable(["Date", "Time", "Event", "Currency", "Importance", "Previous",
                                "Forecast", "Actual", "Value status", "Event status",
                                "Schedule source", "History"])
        card.add(self.table, 1)
        self.count = muted("")
        card.add(self.count)
        self.body.addWidget(card, 1)

    def refresh(self) -> None:
        start = self.start.date().toPython()
        end = self.end.date().toPython() + timedelta(days=1)
        chosen = {k for k, b in self.importance.items() if b.isChecked()}
        rows = queries.calendar(self.ctx.conn, start.isoformat(), end.isoformat(),
                                chosen or {"none"}, self.category.currentData())
        out, colors, tips = [], [], []
        for e in rows:
            when = e["scheduled_at_utc"]
            time_text = local_dt(when, with_date=False) if when and e["time_known"] else "TBA"
            status = e["actual_status"] or ("missing" if e["status"] == "released" else "")
            if e["revisions"]:
                status += f" (+{e['revisions']} revision{'s' if e['revisions'] > 1 else ''})"
            out.append((local_date(when) if when else e["scheduled_date"], time_text, e["name"],
                        e["currency"], e["importance"], num(e["previous"], 2),
                        num(e["consensus"], 2), num(e["actual"], 2), status or "—", e["status"],
                        e["source"] or "—", e["history_tier"]))
            colors.append((None, None, None, None, theme.IMPORTANCE_COLORS[e["importance"]]))
            tips.append((None, e["time_source"], e["reference_period"]))
        self.table.set_rows(out, keys=[e["id"] for e in rows], colors=colors, tooltips=tips)
        self.count.setText(f"{len(rows)} events. Values are never filled in: a dash means "
                           "the value is not available.")
