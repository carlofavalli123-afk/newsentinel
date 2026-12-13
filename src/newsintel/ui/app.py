"""Desktop entry point: startup synchronisation, dashboard, clean exit.

Lifecycle: everything (synchronisation, evaluation, training, notifications) happens inside
this process while its window is open. Closing the window stops timers, cancels background
work at a safe point, waits for it and exits. No service, scheduled task or helper process
is ever created.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from newsintel import APP_NAME, __version__
from newsintel.config.settings import Settings, ensure_dirs, load_settings
from newsintel.db import apply_migrations, connect
from newsintel.db.backup import restore_backup
from newsintel.sync.engine import last_successful_sync
from newsintel.sync.pipeline import prepare_database
from newsintel.ui import theme
from newsintel.ui.context import AppContext, SyncController
from newsintel.ui.icon import app_icon
from newsintel.ui.loading import LoadingScreen
from newsintel.ui.pages.settings_page import pending_restore_path
from newsintel.ui.workers import JobRunner

log = logging.getLogger("newsintel")


def setup_logging(settings: Settings) -> None:
    handler = RotatingFileHandler(settings.log_dir / "newsintel.log", maxBytes=2_000_000,
                                  backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def apply_pending_restore(settings: Settings) -> str | None:
    """Restore a backup chosen in Settings, before the database is opened."""
    marker = pending_restore_path(settings.data_dir)
    if not marker.is_file():
        return None
    backup = Path(marker.read_text(encoding="utf-8").strip())
    marker.unlink()
    try:
        restore_backup(backup, settings.database_path)
    except Exception as exc:
        log.exception("restore failed")
        return f"The backup could not be restored ({exc}). The current database was kept."
    log.info("restored backup %s", backup)
    return f"Backup restored: {backup.name}"


class Application:
    def __init__(self, argv: list[str], data_dir: Path | None = None) -> None:
        self.qt = QApplication.instance() or QApplication(argv)
        self.qt.setApplicationName(APP_NAME)
        self.qt.setApplicationVersion(__version__)
        self.qt.setWindowIcon(app_icon())
        self.qt.setStyleSheet(theme.STYLESHEET)
        self.settings = load_settings(data_dir)
        ensure_dirs(self.settings)
        self.lock = QLockFile(str(self.settings.data_dir / "newsintel.lock"))
        self.window = None
        self.loading = None
        self.ctx: AppContext | None = None
        self.restore_message: str | None = None

    def start(self) -> bool:
        if not self.lock.tryLock(100):
            QMessageBox.information(None, APP_NAME, "NEWSINTEL is already open.")
            return False
        setup_logging(self.settings)
        log.info("NEWSINTEL %s starting", __version__)
        self.restore_message = apply_pending_restore(self.settings)
        conn = connect(self.settings.database_path)
        apply_migrations(conn)
        prepare_database(conn)
        self.ctx = AppContext(self.settings, conn, JobRunner(self.settings.database_path))
        self.ctx.sync = SyncController(self.ctx)
        self.loading = LoadingScreen(last_successful_sync(conn))
        if self.restore_message:
            self.loading.notes.setText(self.restore_message)
        self.loading.show()
        self.loading.show_checking()
        self.ctx.sync.progress.connect(self.loading.update_progress)
        self.ctx.sync.finished.connect(self._startup_done)
        self.loading.cancel_requested.connect(self.ctx.sync.cancel)
        self.loading.open_dashboard.connect(self._open_dashboard)
        self.ctx.sync.start(include_database=True)
        return True

    def _startup_done(self, progress) -> None:
        self.ctx.sync.finished.disconnect(self._startup_done)
        self.ctx.sync.progress.disconnect(self.loading.update_progress)
        self.loading.finish(progress, last_successful_sync(self.ctx.conn))

    def _open_dashboard(self) -> None:
        from newsintel.ui.main_window import MainWindow
        self.window = MainWindow(self.ctx)
        self.window.show()
        self.loading.close()

    def shutdown(self) -> None:
        """Called after the event loop ends; makes sure nothing is left running."""
        if self.ctx is not None:
            if self.ctx.sync is not None and self.ctx.sync.running:
                self.ctx.sync.cancel()
                self.ctx.sync.wait(180_000)
            self.ctx.jobs.shutdown()
            self.ctx.conn.close()
        if self.lock.isLocked():
            self.lock.unlock()
        log.info("NEWSINTEL closed")
        logging.shutdown()


def self_test() -> int:
    """Packaging check: start every part of the application in a throwaway folder, with
    no network access and no window shown, then exit. Used by the Windows build."""
    import os
    import tempfile

    if sys.platform != "win32":
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from newsintel.ui.main_window import MainWindow
    with tempfile.TemporaryDirectory() as tmp:
        qt = QApplication.instance() or QApplication([])
        qt.setStyleSheet(theme.STYLESHEET)
        settings = load_settings(Path(tmp))
        ensure_dirs(settings)
        conn = connect(settings.database_path)
        try:
            apply_migrations(conn)
            prepare_database(conn)
            ctx = AppContext(settings, conn, JobRunner(settings.database_path))
            window = MainWindow(ctx)
            for i in range(window.stack.count()):
                window.nav.setCurrentRow(i)
                window.pages[i].safe_refresh()
                qt.processEvents()
            ctx.jobs.pool.waitForDone(60_000)
            qt.processEvents()
            errors = [p.title for p in window.pages if p.error.text()]
            window.notifier.stop()
            window.refresh_timer.stop()
            ctx.jobs.shutdown()
            window.deleteLater()
        finally:
            conn.close()
    message = (f"self-test FAILED in: {', '.join(errors)}" if errors
               else f"NEWSINTEL {__version__} self-test passed")
    _say(message)
    return 1 if errors else 0


def _say(message: str) -> None:
    # A windowed Windows build has no console: sys.stdout may be None.
    if sys.stdout is not None:
        print(message)


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv)
    if "--self-test" in argv:
        return self_test()
    if "--version" in argv:
        _say(f"NEWSINTEL {__version__}")
        return 0
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = Application(argv)
    try:
        if not app.start():
            return 0
        return app.qt.exec()
    finally:
        app.shutdown()


if __name__ == "__main__":
    sys.exit(main())
