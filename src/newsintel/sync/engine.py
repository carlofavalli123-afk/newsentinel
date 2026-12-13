"""Sync engine: runs units of work with real progress, checkpoints and cancellation.

Each unit declares, before running, exactly how many steps it will perform (for example
one step per missing day of prices). Progress is completed steps over planned steps, so
the bar only moves when work is actually done. A failed unit is recorded with its reason
and the run continues with the next unit.
"""

from __future__ import annotations

import sqlite3
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field

from newsintel.providers.base import ProviderError
from newsintel.timeutil import utc_now_iso


class Cancelled(Exception):
    pass


@dataclass
class Progress:
    total_steps: int
    done_steps: int
    current_label: str
    completed: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)

    @property
    def fraction(self) -> float:
        return 1.0 if self.total_steps == 0 else min(1.0, self.done_steps / self.total_steps)


class UnitContext:
    def __init__(self, engine: SyncEngine, conn: sqlite3.Connection) -> None:
        self._engine = engine
        self.conn = conn

    def step(self, n: int = 1) -> None:
        self._engine._advance(n)

    def check_cancelled(self) -> None:
        if self._engine.cancel_event.is_set():
            raise Cancelled()


@dataclass
class SyncUnit:
    name: str                    # stable identifier
    label: str                   # message shown to the user (Italian)
    plan: Callable[[sqlite3.Connection], int]       # number of steps
    run: Callable[[UnitContext], str]                # returns a short result summary
    optional: bool = True


ProgressCallback = Callable[[Progress], None]


class SyncEngine:
    def __init__(self, conn: sqlite3.Connection, units: list[SyncUnit],
                 on_progress: ProgressCallback | None = None) -> None:
        self.conn = conn
        self.units = units
        self.on_progress = on_progress or (lambda p: None)
        self.cancel_event = threading.Event()
        self._progress = Progress(0, 0, "")
        self._lock = threading.Lock()

    def cancel(self) -> None:
        self.cancel_event.set()

    def _advance(self, n: int) -> None:
        with self._lock:
            self._progress.done_steps += n
        self.on_progress(self._progress)

    def run(self) -> Progress:
        started = utc_now_iso()
        run_id = int(self.conn.execute(
            "INSERT INTO sync_runs(started_at_utc, status) VALUES (?, 'running')", (started,),
        ).lastrowid)

        plans: dict[str, int] = {}
        for unit in self.units:
            try:
                plans[unit.name] = max(0, int(unit.plan(self.conn)))
            except Exception as exc:  # planning failure: unit will be reported as failed
                plans[unit.name] = -1
                self._record(run_id, unit, "failed", f"planning failed: {exc}")
                self._progress.failed.append((unit.label, str(exc)))
        self._progress.total_steps = sum(p for p in plans.values() if p > 0) + sum(
            1 for p in plans.values() if p == 0)
        self.on_progress(self._progress)

        status = "completed"
        for unit in self.units:
            if plans[unit.name] < 0:
                continue
            if self.cancel_event.is_set():
                status = "interrupted"
                break
            self._progress.current_label = unit.label
            self.on_progress(self._progress)
            before = self._progress.done_steps
            ctx = UnitContext(self, self.conn)
            try:
                summary = unit.run(ctx)
            except Cancelled:
                status = "interrupted"
                self._record(run_id, unit, "skipped", "interrupted")
                break
            except ProviderError as exc:
                self._fail(run_id, unit, str(exc))
            except Exception as exc:
                detail = f"{type(exc).__name__}: {exc}"
                self._fail(run_id, unit, detail + "\n" + traceback.format_exc(limit=3))
            else:
                planned = max(plans[unit.name], 1)
                remaining = planned - (self._progress.done_steps - before)
                if remaining > 0:
                    self._advance(remaining)  # unit finished with less work than planned
                self._progress.completed.append(unit.label)
                self._record(run_id, unit, "ok", summary)
                continue
            if not unit.optional and status == "completed":
                status = "failed"

        if status == "completed" and self._progress.failed:
            status = "partial"
        self._progress.current_label = ""
        self.conn.execute(
            "UPDATE sync_runs SET finished_at_utc=?, status=?, units_total=?, units_done=?,"
            " units_failed=? WHERE id=?",
            (utc_now_iso(), status, len(self.units), len(self._progress.completed),
             len(self._progress.failed), run_id),
        )
        self.on_progress(self._progress)
        return self._progress

    def _fail(self, run_id: int, unit: SyncUnit, detail: str) -> None:
        if self.conn.in_transaction:
            self.conn.execute("ROLLBACK")
        self._progress.failed.append((unit.label, detail.splitlines()[0]))
        self._record(run_id, unit, "failed", detail)
        self.on_progress(self._progress)

    def _record(self, run_id: int, unit: SyncUnit, status: str, detail: str) -> None:
        self.conn.execute(
            "INSERT INTO sync_unit_results(sync_run_id, unit, status, detail, finished_at_utc)"
            " VALUES (?,?,?,?,?)", (run_id, unit.name, status, detail, utc_now_iso()),
        )


def last_successful_sync(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT MAX(finished_at_utc) FROM sync_runs WHERE status IN ('completed', 'partial')"
    ).fetchone()
    return row[0] if row else None


def get_checkpoint(conn: sqlite3.Connection, provider: int, dataset: str) -> str | None:
    row = conn.execute("SELECT covered_until_utc FROM sync_checkpoints WHERE provider_id=? AND"
                       " dataset=?", (provider, dataset)).fetchone()
    return row[0] if row else None


def set_checkpoint(conn: sqlite3.Connection, provider: int, dataset: str,
                   covered_until: str | None, error: str | None = None) -> None:
    now = utc_now_iso()
    conn.execute(
        "INSERT INTO sync_checkpoints(provider_id, dataset, covered_until_utc, last_success_utc,"
        " last_error) VALUES (?,?,?,?,?) ON CONFLICT(provider_id, dataset) DO UPDATE SET"
        " covered_until_utc=COALESCE(excluded.covered_until_utc, covered_until_utc),"
        " last_success_utc=CASE WHEN excluded.last_error IS NULL THEN excluded.last_success_utc"
        " ELSE last_success_utc END, last_error=excluded.last_error",
        (provider, dataset, covered_until, now if error is None else None, error),
    )
