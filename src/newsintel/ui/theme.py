"""Dark theme in the spirit of professional trading terminals."""

from __future__ import annotations

BG = "#0b0e14"
PANEL = "#121722"
PANEL_ALT = "#171d2b"
BORDER = "#232b3b"
TEXT = "#d6dbe5"
MUTED = "#7d879a"
ACCENT = "#e0b450"        # gold
LONG = "#26a69a"
SHORT = "#ef5350"
NEUTRAL = "#8a94a6"
WARN = "#f0a030"
INFO = "#4f8ff7"

DIRECTION_COLORS = {"LONG": LONG, "SHORT": SHORT, "NEUTRAL": NEUTRAL}
IMPORTANCE_COLORS = {"high": SHORT, "medium": WARN, "low": MUTED}

STYLESHEET = f"""
* {{ font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif; font-size: 10pt; }}
QWidget {{ background: {BG}; color: {TEXT}; }}
QMainWindow::separator {{ background: {BORDER}; width: 1px; }}
QFrame#Card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px; }}
QLabel#CardTitle {{ color: {MUTED}; font-size: 9pt; font-weight: 600; letter-spacing: 1px;
                    background: transparent; }}
QLabel#TileValue {{ font-size: 16pt; font-weight: 600; background: transparent; }}
QLabel#TileCaption {{ color: {MUTED}; font-size: 8.5pt; background: transparent; }}
QLabel#PageTitle {{ font-size: 15pt; font-weight: 600; }}
QLabel#Muted {{ color: {MUTED}; background: transparent; }}
QLabel {{ background: transparent; }}
QListWidget#Nav {{ background: {PANEL}; border: none; border-right: 1px solid {BORDER};
                   padding-top: 8px; outline: 0; }}
QListWidget#Nav::item {{ padding: 10px 16px; color: {MUTED}; border-left: 3px solid transparent; }}
QListWidget#Nav::item:selected {{ background: {PANEL_ALT}; color: {TEXT};
                                  border-left: 3px solid {ACCENT}; }}
QListWidget#Nav::item:hover {{ color: {TEXT}; }}
QTableWidget, QTableView, QTreeWidget, QListWidget {{ background: {PANEL};
    alternate-background-color: {PANEL_ALT};
    border: 1px solid {BORDER}; border-radius: 6px; gridline-color: {BORDER};
    selection-background-color: #24324a; selection-color: {TEXT}; }}
QHeaderView::section {{ background: {PANEL_ALT}; color: {MUTED}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 6px; font-weight: 600; }}
QPushButton {{ background: {PANEL_ALT}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 6px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: {MUTED}; }}
QPushButton#Primary {{ background: {ACCENT}; color: #111; border: none; font-weight: 600; }}
QLineEdit, QComboBox, QDateEdit, QSpinBox {{ background: {PANEL_ALT}; border: 1px solid {BORDER};
    border-radius: 6px; padding: 4px 8px; }}
QComboBox QAbstractItemView {{ background: {PANEL_ALT}; selection-background-color: #24324a; }}
QProgressBar {{ background: {PANEL_ALT}; border: 1px solid {BORDER}; border-radius: 5px;
    text-align: center; height: 14px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 6px; top: -1px; }}
QTabBar::tab {{ background: {PANEL}; color: {MUTED}; padding: 7px 16px; border: 1px solid {BORDER};
    border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ color: {TEXT}; background: {PANEL_ALT}; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: {BG}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QCheckBox {{ background: transparent; }}
QStatusBar {{ background: {PANEL}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QToolTip {{ background: {PANEL_ALT}; color: {TEXT}; border: 1px solid {BORDER}; }}
"""
