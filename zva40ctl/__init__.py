"""ZVA40 Controller - aquisição de parâmetros S no R&S ZVA40."""

import os

# Garante que Qt, pyqtgraph e qtawesome usem o mesmo binding (PySide6).
os.environ.setdefault("QT_API", "pyside6")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")

__version__ = "4.0.0"
APP_NAME = "ZVA40 Controller"
