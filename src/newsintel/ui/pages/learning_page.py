"""Self-Learning Monitor: evaluations, the active model, retraining decisions, rollback."""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QProgressBar, QPushButton

from newsintel.learning import registry, retrain
from newsintel.learning.performance import latest_snapshot
from newsintel.ui import queries, theme
from newsintel.ui.fmt import DASH, local_dt, num, pct
from newsintel.ui.pages.base import Page
from newsintel.ui.widgets import Card, DataTable, TileRow, hbox, muted

OUTCOME_COLORS = {"promoted": theme.LONG, "rejected": theme.MUTED, "failed": theme.SHORT}


class LearningPage(Page):
    title = "Self-Learning Monitor"
    subtitle = ("Learning happens only while NEWSINTEL is open. A new model replaces the "
                "active one only after a significant out-of-sample improvement.")

    def build(self) -> None:
        self.tiles = TileRow(["Last synchronisation", "Last evaluation", "Evaluated predictions",
                              "Active model", "Dataset version", "Latest live accuracy"],
                             columns=6)
        self.body.addWidget(self.tiles)
        status = Card("Retraining status")
        self.status = muted("")
        status.add(self.status)
        self.assess_btn = QPushButton("Run retraining assessment now")
        self.assess_btn.setToolTip("Replays every candidate walk-forward and promotes one only "
                                   "if it is significantly better. Can take a few minutes.")
        self.assess_btn.clicked.connect(self._assess)
        self.rollback_btn = QPushButton("Roll back to the previous model")
        self.rollback_btn.clicked.connect(self._rollback)
        status.add(hbox(self.assess_btn, self.rollback_btn))
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        status.add(self.progress)
        self.body.addWidget(status)
        runs = Card("Previous retraining results")
        self.runs = DataTable(["Finished", "Candidate", "Decision", "Paired events",
                               "Log-loss gain / event", "t", "Dataset", "Reason"])
        self.runs.setMinimumHeight(260)
        runs.add(self.runs)
        self.body.addWidget(runs)
        models = Card("Model versions")
        self.models = DataTable(["Label", "Kind", "Status", "Parameters", "Dataset",
                                 "Predictions made", "Created"])
        self.models.setMinimumHeight(200)
        models.add(self.models)
        self.body.addWidget(models)
        self.body.addStretch(1)

    def refresh(self) -> None:
        conn = self.ctx.conn
        info = queries.learning_status(conn)
        sync = queries.sync_status(conn)
        t = self.tiles.tiles
        t["Last synchronisation"].set(local_dt(sync["last_success"]) if sync["last_success"]
                                      else "never")
        t["Last evaluation"].set(local_dt(info["last_evaluation"]))
        t["Evaluated predictions"].set(str(info["evaluated_predictions"]),
                                       f"{info['evaluated_horizons']} horizons · "
                                       f"{info['predictions']} predictions stored")
        active = info["active"]
        t["Active model"].set(active["label"] if active else DASH,
                              active["kind"] if active else "")
        ds = (active or {}).get("dataset_label") or (info["latest_dataset"] or {}).get("label")
        t["Dataset version"].set(ds or DASH, f"{info['measured_events']} measured events")
        live = latest_snapshot(conn, "live")
        o = (live or {}).get("overall", {})
        t["Latest live accuracy"].set(pct(o.get("accuracy"), 1), f"n={o.get('n', 0)}")
        due, why = retrain.is_due(conn, self.ctx.now())
        self.status.setText(
            ("Assessment due at the next synchronisation: " if due else "Not due: ") + why
            + f". Rule: weekly or after {retrain.NEW_EVENTS_TRIGGER} new events; promotion needs "
              f"paired t > {retrain.T_THRESHOLD:g} over at least {retrain.MIN_PAIRED_EVENTS} "
              "events of the last two years.")
        rows, colors = [], []
        for r in queries.training_runs(conn):
            comp = r["report"].get("comparison", {})
            rows.append((local_dt(r["finished_at_utc"]), r["label"], r["outcome"],
                         comp.get("n_events", DASH), num(comp.get("mean_improvement"), 4),
                         num(comp.get("t_stat"), 2), r["report"].get("dataset", DASH),
                         r["log_text"] or ""))
            colors.append((None, None, OUTCOME_COLORS.get(r["outcome"])))
        self.runs.set_rows(rows, colors=colors)
        self.models.set_rows([(m["label"], m["kind"], m["status"], m["params_json"],
                               m["dataset"] or DASH, m["predictions"],
                               local_dt(m["created_at_utc"])) for m in queries.models(conn)],
                             colors=[(None, None, theme.ACCENT if m["status"] == "active"
                                      else None) for m in queries.models(conn)])
        retired = conn.execute("SELECT COUNT(*) FROM model_versions WHERE status='retired'"
                               ).fetchone()[0]
        self.rollback_btn.setEnabled(retired > 0)

    def _assess(self) -> None:
        if self.ctx.sync is not None and self.ctx.sync.running:
            self.status.setText("A synchronisation is running; try again when it has finished.")
            return
        self.assess_btn.setEnabled(False)
        now = self.ctx.now()
        steps = {"n": 0}

        def work(conn, report):
            total = 1 + len(retrain.candidates_for(registry.ensure_baseline(conn)))

            def step():
                steps["n"] += 1
                report(steps["n"], total)

            return retrain.assess(conn, now, force=True, on_step=step,
                                  check_cancelled=lambda: report(steps["n"], total))

        self.ctx.jobs.submit(work, self._assessed, self._failed, self._progress)

    def _progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, total)
        self.progress.setValue(done)

    def _failed(self, message: str) -> None:
        self.assess_btn.setEnabled(True)
        self.status.setText(f"Assessment stopped: {message}")

    def _assessed(self, result) -> None:
        self.assess_btn.setEnabled(True)
        self.safe_refresh()
        if not result.ran:
            self.status.setText(f"Assessment not run: {result.reason}")
        elif result.promoted:
            self.status.setText(f"New active model: {result.promoted}.")
        else:
            self.status.setText("Active model kept: no candidate was significantly better.")

    def _rollback(self) -> None:
        answer = QMessageBox.question(
            self, "Roll back model",
            "Re-activate the most recently replaced model? Existing predictions are not "
            "changed; new predictions will use the restored model.")
        if answer != QMessageBox.Yes:
            return
        restored = registry.rollback(self.ctx.conn)
        self.safe_refresh()
        self.status.setText(f"Active model is now {restored.label}." if restored
                            else "No previous model to restore.")
