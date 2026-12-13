"""Background work: synchronisation and analyses run off the interface thread.

Every job opens its own SQLite connection (connections are bound to their thread) and
closes it when done. Jobs check a cancel flag so that closing the window stops them; no
work continues after NEWSINTEL exits.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import traceback
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThread, QThreadPool, Signal

from newsintel.db import connect
from newsintel.sync.engine import Cancelled, Progress, SyncEngine

log = logging.getLogger(__name__)


class JobSignals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)


class Job(QRunnable):
    """Run ``fn(conn, report)`` in the thread pool. ``report(done, total)`` raises
    ``Cancelled`` once the job has been cancelled."""

    def __init__(self, db_path: Path, fn: Callable[[sqlite3.Connection, Callable], object],
                 cancel: threading.Event) -> None:
        super().__init__()
        self.db_path, self.fn, self.cancel = db_path, fn, cancel
        self.signals = JobSignals()
        self.setAutoDelete(True)

    def run(self) -> None:
        conn = None
        try:
            conn = connect(self.db_path)

            def report(done: int, total: int) -> None:
                if self.cancel.is_set():
                    raise Cancelled()
                self.signals.progress.emit(done, total)

            result = self.fn(conn, report)
        except Cancelled:
            self.signals.failed.emit("cancelled")
        except Exception as exc:  # reported to the page that started the job
            log.exception("background job failed")
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.signals.done.emit(result)
        finally:
            if conn is not None:
                conn.close()


class JobRunner:
    """Owns the thread pool; ``shutdown`` cancels running jobs and waits for them."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(2)
        self.cancel = threading.Event()

    def submit(self, fn, on_done=None, on_failed=None, on_progress=None) -> Job:
        job = Job(self.db_path, fn, self.cancel)
        if on_done:
            job.signals.done.connect(on_done)
        if on_failed:
            job.signals.failed.connect(on_failed)
        if on_progress:
            job.signals.progress.connect(on_progress)
        self.pool.start(job)
        return job

    def shutdown(self, timeout_ms: int = 120_000) -> bool:
        self.cancel.set()
        return self.pool.waitForDone(timeout_ms)


class SyncThread(QThread):
    """Runs one synchronisation (a list of units) with real progress."""

    progress = Signal(object)          # a snapshot of Progress
    finished_with = Signal(object)     # final Progress, or None on a crash
    crashed = Signal(str)

    def __init__(self, db_path: Path, build_units: Callable[[], tuple[list, Callable]],
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.db_path = db_path
        self.build_units = build_units
        self.engine: SyncEngine | None = None
        self._cancel_requested = False

    def cancel(self) -> None:
        self._cancel_requested = True
        if self.engine is not None:
            self.engine.cancel()

    def run(self) -> None:
        conn = None
        cleanup = None
        try:
            conn = connect(self.db_path)
            units, cleanup = self.build_units()
            self.engine = SyncEngine(conn, units, self._emit)
            if self._cancel_requested:
                self.engine.cancel()
            final = self.engine.run()
            self.finished_with.emit(_copy(final))
        except Exception:
            log.exception("synchronisation crashed")
            self.crashed.emit(traceback.format_exc(limit=3))
            self.finished_with.emit(None)
        finally:
            if cleanup:
                cleanup()
            if conn is not None:
                conn.close()

    def _emit(self, p: Progress) -> None:
        self.progress.emit(_copy(p))


def _copy(p: Progress) -> Progress:
    return Progress(p.total_steps, p.done_steps, p.current_label, list(p.completed),
                    list(p.failed))
