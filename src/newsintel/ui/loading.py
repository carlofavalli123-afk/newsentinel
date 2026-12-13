"""Startup loading screen. The bar shows completed work over planned work, nothing else."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from newsintel import __version__
from newsintel.sync.engine import Progress
from newsintel.ui import theme
from newsintel.ui.fmt import local_dt
from newsintel.ui.widgets import muted

INIT = "Inizializzazione NEWSINTEL..."
CHECKING = "Controllo degli ultimi aggiornamenti..."
DONE_OK = "Ottimizzazione completata."
AUTO_OPEN_MS = 2500


def done_message(progress: Progress | None, interrupted: bool) -> str:
    """Final message. Success is only claimed when every operation succeeded."""
    if progress is None:
        return "Sincronizzazione non riuscita: i dati salvati restano disponibili."
    if interrupted:
        return "Sincronizzazione interrotta: riprenderà dal punto raggiunto."
    if progress.failed:
        n = len(progress.failed)
        return (f"Sincronizzazione completata con {n} "
                f"{'operazione non riuscita' if n == 1 else 'operazioni non riuscite'}.")
    return DONE_OK


def missing_data_notes(progress: Progress) -> list[str]:
    notes = []
    for label, reason in progress.failed:
        low = reason.lower()
        if "api key" in low or "no free api key" in low:
            notes.append(f"{label} chiave API gratuita non configurata (Impostazioni).")
        elif "unavailable" in low or "timeout" in low or "connect" in low:
            notes.append(f"{label} fonte non raggiungibile; verrà ritentata al prossimo avvio.")
    return notes


class LoadingScreen(QWidget):
    open_dashboard = Signal()
    cancel_requested = Signal()

    def __init__(self, last_success: str | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("NEWSINTEL")
        self.setMinimumSize(640, 520)
        self.finished = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 34, 40, 28)
        lay.setSpacing(10)
        brand = QLabel("NEWSINTEL")
        brand.setStyleSheet(f"color: {theme.ACCENT}; font-size: 26pt; font-weight: 700;"
                            " letter-spacing: 4px;")
        lay.addWidget(brand)
        lay.addWidget(muted(f"XAUUSD economic news intelligence · v{__version__}"))
        lay.addSpacing(16)
        self.current = QLabel(INIT)
        self.current.setStyleSheet("font-size: 12pt; font-weight: 600;")
        lay.addWidget(self.current)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setFormat("%p%")
        lay.addWidget(self.bar)
        self.steps = muted("")
        lay.addWidget(self.steps)
        lists = QHBoxLayout()
        self.completed = QListWidget()
        self.failed = QListWidget()
        for title, widget in (("Operazioni completate", self.completed),
                              ("Operazioni non riuscite", self.failed)):
            col = QVBoxLayout()
            col.addWidget(muted(title))
            col.addWidget(widget)
            lists.addLayout(col)
        lay.addLayout(lists, 1)
        self.notes = muted("")
        self.notes.setStyleSheet(f"color: {theme.WARN};")
        lay.addWidget(self.notes)
        self.last_sync = muted("Ultima sincronizzazione riuscita: "
                               + (local_dt(last_success) if last_success else "mai"))
        lay.addWidget(self.last_sync)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_btn = QPushButton("Annulla e apri")
        self.cancel_btn.setToolTip("Interrompe la sincronizzazione: il lavoro già svolto è "
                                   "salvato e riprenderà al prossimo avvio.")
        self.cancel_btn.clicked.connect(self._cancel)
        self.open_btn = QPushButton("Apri dashboard")
        self.open_btn.setObjectName("Primary")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._open)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.open_btn)
        lay.addLayout(buttons)
        self._interrupted = False
        self._opened = False

    def _cancel(self) -> None:
        self._interrupted = True
        self.cancel_btn.setEnabled(False)
        self.current.setText("Interruzione in corso: completamento dell'operazione attuale...")
        self.cancel_requested.emit()

    def _open(self) -> None:
        if not self.finished or self._opened:
            return
        self._opened = True
        self.open_dashboard.emit()

    def show_checking(self) -> None:
        self.current.setText(CHECKING)

    def update_progress(self, p: Progress) -> None:
        self.bar.setValue(int(round(p.fraction * 1000)))
        if p.current_label and not self._interrupted:
            self.current.setText(p.current_label)
        self.steps.setText(f"{p.done_steps} di {p.total_steps} passaggi completati")
        if self.completed.count() != len(p.completed):
            self.completed.clear()
            for label in p.completed:
                item = QListWidgetItem("✓  " + label.rstrip("."))
                item.setForeground(Qt.GlobalColor.green)
                self.completed.addItem(item)
            self.completed.scrollToBottom()
        if self.failed.count() != len(p.failed):
            self.failed.clear()
            for label, reason in p.failed:
                item = QListWidgetItem("✗  " + label.rstrip("."))
                item.setToolTip(reason)
                item.setForeground(Qt.GlobalColor.red)
                self.failed.addItem(item)
        notes = missing_data_notes(p)
        self.notes.setText("\n".join(notes))

    def finish(self, p: Progress | None, last_success: str | None) -> None:
        self.finished = True
        if p is not None:
            self.update_progress(p)
        message = done_message(p, self._interrupted)
        self.current.setText(message)
        self.current.setStyleSheet("font-size: 12pt; font-weight: 600; color: "
                                   + (theme.LONG if message == DONE_OK else theme.WARN) + ";")
        self.last_sync.setText("Ultima sincronizzazione riuscita: "
                               + (local_dt(last_success) if last_success else "mai"))
        self.cancel_btn.setEnabled(False)
        self.open_btn.setEnabled(True)
        QTimer.singleShot(AUTO_OPEN_MS, self._open)
