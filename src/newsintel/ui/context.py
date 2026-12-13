"""Shared state of the running application."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from newsintel.config.settings import Settings, load_settings
from newsintel.sync.engine import Progress
from newsintel.ui.workers import JobRunner, SyncThread


class SyncController(QObject):
    """Runs at most one synchronisation at a time, inside the application."""

    started = Signal()
    progress = Signal(object)
    finished = Signal(object)

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.thread: SyncThread | None = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.isRunning()

    def start(self, include_database: bool) -> bool:
        if self.running:
            return False
        settings = self.ctx.settings

        def build():
            from newsintel.sync.pipeline import Clients, build_startup_units
            clients = Clients.create(settings)
            return (build_startup_units(settings, clients, include_database=include_database),
                    clients.close)

        self.thread = SyncThread(self.ctx.db_path, build)
        self.thread.progress.connect(self.progress)
        self.thread.finished_with.connect(self._done)
        self.started.emit()
        self.thread.start()
        return True

    def _done(self, progress: Progress | None) -> None:
        self.finished.emit(progress)

    def cancel(self) -> None:
        if self.thread is not None:
            self.thread.cancel()

    def wait(self, timeout_ms: int) -> bool:
        if self.thread is None:
            return True
        return self.thread.wait(timeout_ms)


@dataclass
class AppContext:
    settings: Settings
    conn: sqlite3.Connection          # interface thread only
    jobs: JobRunner
    sync: SyncController | None = None

    @property
    def db_path(self) -> Path:
        return self.settings.database_path

    def reload_settings(self) -> None:
        self.settings = load_settings(self.settings.data_dir)

    @staticmethod
    def now() -> datetime:
        return datetime.now(UTC).replace(microsecond=0)
