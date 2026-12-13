"""Write packaging/newsintel.ico from the icon drawn in code (no binary file in git)."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

from newsintel.ui.icon import app_pixmap  # noqa: E402

app = QGuiApplication(sys.argv)
target = Path(__file__).with_name("newsintel.ico")
if not app_pixmap(256).save(str(target), "ICO"):
    sys.exit("could not write the icon")
print(f"icon written: {target}")
