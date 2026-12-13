"""Settings: free API keys, notifications, backups, exports and data sources."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QWidget,
)

from newsintel import __version__
from newsintel.config.settings import API_KEY_ENV_VARS, file_api_keys, save_settings
from newsintel.db.backup import create_backup, list_backups
from newsintel.db.export import EXPORTABLE_TABLES, export_csv, export_json
from newsintel.db.integrity import check_integrity
from newsintel.ui import queries, theme
from newsintel.ui.fmt import local_dt
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, DataTable, hbox, muted

KEY_HELP = {
    "fred": ("FRED (St. Louis Fed)", "https://fredaccount.stlouisfed.org/apikeys"),
    "bls": ("BLS (Bureau of Labor Statistics)", "https://data.bls.gov/registrationEngine/"),
    "bea": ("BEA (Bureau of Economic Analysis)", "https://apps.bea.gov/API/signup/"),
}
RESTORE_MARKER = "restore_pending.txt"


def pending_restore_path(data_dir: Path) -> Path:
    return Path(data_dir) / RESTORE_MARKER


class SettingsPage(Page):
    title = "Settings"
    subtitle = (f"NEWSINTEL {__version__}. All keys are free; they are stored only in your "
                "local settings file and never sent anywhere except to their own provider.")

    def build(self) -> None:
        s = self.ctx.settings
        keys_card = Card("Free API keys")
        form = QFormLayout()
        self.key_edits: dict[str, QLineEdit] = {}
        stored = file_api_keys(s.data_dir)
        for provider, (name, url) in KEY_HELP.items():
            edit = QLineEdit(stored.get(provider, ""))
            edit.setEchoMode(QLineEdit.Password)
            edit.setPlaceholderText("not configured")
            env = API_KEY_ENV_VARS[provider]
            link = QLabel(f'<a href="{url}" style="color:{theme.ACCENT}">get a free key</a>'
                          f' · or set {env}')
            link.setOpenExternalLinks(True)
            self.key_edits[provider] = edit
            form.addRow(name, hbox(edit, link))
        holder = QWidget()
        holder.setLayout(form)
        keys_card.add(holder)
        keys_card.add(muted("Without a FRED key the economic calendar history cannot be "
                            "synchronised; prices, Treasury, Fed and weekly consensus still work."))
        self.body.addWidget(keys_card)

        notif = Card("Notifications and refresh (only while NEWSINTEL is open)")
        self.notify_enabled = QCheckBox("Show desktop notifications")
        self.notify_enabled.setChecked(s.notifications_enabled)
        self.alerts = {m: QCheckBox(f"{m} minutes before") for m in (30, 15, 5)}
        for m, box in self.alerts.items():
            box.setChecked(m in s.alert_minutes)
        self.refresh_minutes = QSpinBox()
        self.refresh_minutes.setRange(0, 240)
        self.refresh_minutes.setSuffix(" min")
        self.refresh_minutes.setValue(s.refresh_minutes)
        self.refresh_minutes.setToolTip("0 turns the in-app refresh off.")
        notif.add(self.notify_enabled)
        notif.add(hbox(QLabel("Event alerts:"), *self.alerts.values()))
        notif.add(hbox(QLabel("Check for new data every"), self.refresh_minutes))
        self.body.addWidget(notif)

        data = Card("Database")
        self.backup_keep = QSpinBox()
        self.backup_keep.setRange(1, 100)
        self.backup_keep.setValue(s.backup_keep)
        data.add(hbox(QLabel("Keep"), self.backup_keep, QLabel("automatic backups")))
        self.save_btn = QPushButton("Save settings")
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(self._save)
        self.sync_btn = QPushButton("Synchronise now")
        self.sync_btn.clicked.connect(self._sync)
        self.backup_btn = QPushButton("Back up now")
        self.backup_btn.clicked.connect(self._backup)
        self.restore_btn = QPushButton("Restore a backup…")
        self.restore_btn.clicked.connect(self._restore)
        self.check_btn = QPushButton("Check integrity")
        self.check_btn.clicked.connect(self._check)
        self.folder_btn = QPushButton("Open data folder")
        self.folder_btn.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.ctx.settings.data_dir))))
        data.add(hbox(self.save_btn, self.sync_btn, self.backup_btn, self.restore_btn,
                      self.check_btn, self.folder_btn))
        self.table_choice = QComboBox()
        for t in EXPORTABLE_TABLES:
            self.table_choice.addItem(t)
        self.format_choice = QComboBox()
        self.format_choice.addItems(["CSV", "JSON"])
        self.export_btn = QPushButton("Export…")
        self.export_btn.clicked.connect(self._export)
        data.add(hbox(QLabel("Export table"), self.table_choice, self.format_choice,
                      self.export_btn))
        self.message = muted("")
        data.add(self.message)
        data.add(muted(f"Data folder: {s.data_dir}"))
        self.body.addWidget(data)

        sources = Card("Data sources")
        self.sources = DataTable(["Provider", "Dataset", "Covered until", "Last success",
                                  "Last error"])
        self.sources.setMinimumHeight(260)
        sources.add(self.sources)
        self.body.addWidget(sources)
        self.body.addStretch(1)

    def refresh(self) -> None:
        rows = queries.source_status(self.ctx.conn)
        self.sources.set_rows(
            [(r["name"], r["dataset"], local_dt(r["covered_until_utc"]),
              local_dt(r["last_success_utc"]), r["last_error"] or "") for r in rows],
            colors=[(None,) * 4 + (theme.SHORT if r["last_error"] else None,) for r in rows])
        self.sync_btn.setEnabled(self.ctx.sync is not None and not self.ctx.sync.running)

    def _save(self) -> None:
        minutes = tuple(m for m, b in self.alerts.items() if b.isChecked())
        try:
            path = save_settings(
                self.ctx.settings.data_dir,
                file_api_keys={k: e.text() for k, e in self.key_edits.items()},
                backup_keep=self.backup_keep.value(),
                notifications_enabled=self.notify_enabled.isChecked(),
                alert_minutes=minutes, refresh_minutes=self.refresh_minutes.value())
        except ValueError as exc:
            self.message.setText(f"Not saved: {exc}")
            return
        self.ctx.reload_settings()
        self.message.setText(f"Saved to {path}. New keys are used from the next "
                             "synchronisation.")
        window = self.window()
        if hasattr(window, "apply_settings"):
            window.apply_settings()

    def _sync(self) -> None:
        if self.ctx.sync is not None and self.ctx.sync.start(include_database=False):
            self.sync_btn.setEnabled(False)
            self.message.setText("Synchronisation started; progress is shown in the status bar.")

    def _backup(self) -> None:
        path = create_backup(self.ctx.conn, self.ctx.settings.backup_dir,
                             self.ctx.settings.backup_keep)
        self.message.setText(f"Verified backup written: {path}")

    def _restore(self) -> None:
        backups = list_backups(self.ctx.settings.backup_dir)
        if not backups:
            self.message.setText("No backups found.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose a backup",
                                              str(self.ctx.settings.backup_dir),
                                              "SQLite backups (*.sqlite3 *.db *.bak *)")
        if not path:
            return
        answer = QMessageBox.question(
            self, "Restore backup",
            "The backup will replace the current database the next time NEWSINTEL starts. "
            "The current database is kept as a .pre-restore copy. Continue?")
        if answer != QMessageBox.Yes:
            return
        pending_restore_path(self.ctx.settings.data_dir).write_text(path, encoding="utf-8")
        self.message.setText("Restore scheduled: restart NEWSINTEL to apply it.")

    def _check(self) -> None:
        report = check_integrity(self.ctx.conn)
        self.message.setText("Integrity check passed." if report.ok else
                             "Integrity check FAILED: " + "; ".join(report.problems[:5]))

    def _export(self) -> None:
        table = self.table_choice.currentText()
        ext = self.format_choice.currentText().lower()
        default = str(self.ctx.settings.export_dir / f"{table}.{ext}")
        path, _ = QFileDialog.getSaveFileName(self, "Export", default, f"*.{ext}")
        if not path:
            return
        writer = export_csv if ext == "csv" else export_json
        count = writer(self.ctx.conn, table, Path(path))
        self.message.setText(f"Exported {count} rows to {path}")
