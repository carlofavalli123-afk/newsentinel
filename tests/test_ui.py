"""Desktop interface: every section renders, the loading screen tells the truth, and
closing the application leaves nothing running. Uses SYNTHETIC data and an offscreen
display; no network access (the synchronisation units are replaced)."""

from __future__ import annotations

import os
import sqlite3
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from newsintel.config.settings import ensure_dirs, load_settings  # noqa: E402
from newsintel.sync.engine import Progress, SyncUnit  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


def pump(app, seconds: float = 0.3, until=None, timeout: float = 30.0) -> None:
    end = time.time() + (timeout if until else seconds)
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return
        time.sleep(0.01)
    if until is not None:
        raise AssertionError("condition not reached in time")


@pytest.fixture
def ui_ctx(qapp, tmp_path):
    from newsintel.db import apply_migrations, connect
    from newsintel.predict.engine import generate_predictions
    from newsintel.ui.context import AppContext, SyncController
    from newsintel.ui.workers import JobRunner
    from tests.test_predict import NOW, _seed
    settings = load_settings(tmp_path)
    ensure_dirs(settings)
    conn = connect(settings.database_path)
    apply_migrations(conn)
    _seed(conn)
    generate_predictions(conn, NOW)
    ctx = AppContext(settings, conn, JobRunner(settings.database_path))
    ctx.sync = SyncController(ctx)
    ctx.now = staticmethod(lambda: NOW)
    yield ctx
    ctx.jobs.shutdown()
    conn.close()


def test_every_section_renders_without_errors(qapp, ui_ctx):
    from newsintel.ui.main_window import SECTIONS, MainWindow
    window = MainWindow(ui_ctx)
    window.show()
    assert window.nav.count() == len(SECTIONS) == 11
    for i, page in enumerate(window.pages):
        window.nav.setCurrentRow(i)
        pump(qapp, 0.2)
        ui_ctx.jobs.pool.waitForDone(60_000)
        pump(qapp, 0.2)
        assert not page.error.isVisible(), f"{page.title}: {page.error.text()}"
    predictions = window.pages[2]
    texts = {predictions.list.cell_text(r, 2) for r in range(predictions.list.rowCount())}
    assert "INSUFFICIENT DATA" in texts                 # JOLTS has no history
    window.close()
    assert not window.notifier.timer.isActive() and not window.refresh_timer.isActive()
    assert ui_ctx.jobs.pool.activeThreadCount() == 0


def test_probability_bar_never_invents_values(qapp):
    from newsintel.ui.widgets import ProbabilityBar
    bar = ProbabilityBar()
    bar.set_probabilities(None)
    assert bar.probs is None and bar.toolTip() == ""
    bar.set_probabilities({"LONG": 0.5, "NEUTRAL": 0.2, "SHORT": 0.3})
    assert "LONG 50%" in bar.toolTip()


def test_loading_messages_claim_success_only_without_failures(qapp):
    from newsintel.ui.loading import DONE_OK, LoadingScreen, done_message, missing_data_notes
    ok = Progress(10, 10, "", ["a", "b"], [])
    failed = Progress(10, 10, "", ["a"], [("Sincronizzando il calendario economico...",
                                           "fred: no free API key configured")])
    assert done_message(ok, False) == DONE_OK
    assert done_message(failed, False) != DONE_OK
    assert done_message(ok, True) != DONE_OK
    assert done_message(None, False) != DONE_OK
    assert "chiave API" in missing_data_notes(failed)[0]
    screen = LoadingScreen(None)
    screen.update_progress(Progress(8, 2, "Aggiornando i dati XAUUSD...", ["x"], []))
    assert screen.bar.value() == 250                    # 2 of 8 steps, nothing more
    assert screen.current.text() == "Aggiornando i dati XAUUSD..."
    assert not screen.open_btn.isEnabled()
    screen.finish(failed, None)
    assert screen.open_btn.isEnabled() and screen.failed.count() == 1
    assert screen.current.text() != DONE_OK
    screen.close()


def test_startup_sync_dashboard_and_clean_shutdown(qapp, tmp_path, monkeypatch):
    """Full lifecycle with fake units: loading screen, dashboard, exit with nothing left."""
    import newsintel.sync.pipeline as pipeline
    from newsintel.ui import app as app_module
    from newsintel.ui.loading import DONE_OK

    def fake_units(settings, clients, since=None, include_database=True):
        def run(ctx):
            ctx.step()
            ctx.step()
            return "ok"
        units = [pipeline.database_unit(settings)] if include_database else []
        return units + [SyncUnit("fake", "Aggiornando gli ultimi dati...", lambda c: 2, run)]

    monkeypatch.setattr(pipeline, "build_startup_units", fake_units)
    monkeypatch.setattr(app_module, "setup_logging", lambda settings: None)
    application = app_module.Application([], data_dir=tmp_path)
    assert application.start()
    pump(qapp, until=lambda: application.loading.finished, timeout=60)
    assert application.loading.current.text() == DONE_OK
    assert application.loading.bar.value() == 1000
    application.loading.open_btn.click()
    pump(qapp, until=lambda: application.window is not None)
    window = application.window
    assert window.isVisible()
    runs = application.ctx.conn.execute("SELECT status FROM sync_runs").fetchall()
    assert [r[0] for r in runs] == ["completed"]
    assert list((tmp_path / "backups").glob("*.sqlite3"))       # startup backup was made
    window.close()
    application.shutdown()
    assert not application.ctx.sync.running
    assert not application.lock.isLocked()
    with pytest.raises(sqlite3.ProgrammingError):
        application.ctx.conn.execute("SELECT 1")                # connection closed


def test_packaged_self_test_mode(qapp, tmp_path, monkeypatch):
    """The check run against the built .exe also passes from source."""
    from newsintel.ui import app as app_module
    monkeypatch.setenv("NEWSINTEL_DATA_DIR", str(tmp_path))
    assert app_module.main(["newsintel", "--self-test"]) == 0
