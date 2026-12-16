"""Tema escuro sóbrio, no estilo de software de instrumentação."""

BG = "#15181d"
PANEL = "#1d2128"
PANEL_2 = "#252a33"
BORDER = "#323844"
TEXT = "#e6e9ef"
MUTED = "#9aa3b2"
ACCENT = "#4c9aff"
GREEN = "#2fbf71"
RED = "#e5484d"
AMBER = "#f5a524"

# cores das curvas: alto contraste no fundo escuro, distinguíveis entre si
TRACE_COLORS = ["#4c9aff", "#f5a524", "#2fbf71", "#e5484d", "#b48cff",
                "#3dd6d0", "#ff7eb6", "#d6d65c"]
PARAM_COLORS = {"S11": "#f5a524", "S21": "#4c9aff", "S12": "#3dd6d0", "S22": "#ff7eb6"}

QSS = f"""
* {{ font-family: "Segoe UI"; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QWidget#central {{ background: {BG}; }}
QDialog, QMessageBox, QProgressDialog, QInputDialog {{ background: {PANEL}; }}
QMessageBox QLabel {{ color: {TEXT}; }}
QWidget#sidebar {{ background: {PANEL}; border-right: 1px solid {BORDER}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}

QGroupBox {{
    border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px;
    padding: 10px 8px 8px 8px; background: {PANEL};
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 10px; padding: 0 4px;
    color: {MUTED}; font-weight: 600; text-transform: uppercase; font-size: 8.5pt;
    letter-spacing: 1px;
}}
QLabel {{ background: transparent; }}
QLabel[role="hint"] {{ color: {MUTED}; font-size: 9pt; }}
QLabel[role="error"] {{ color: {RED}; font-size: 9pt; }}
QLabel#title {{ font-size: 15pt; font-weight: 600; }}
QLabel#subtitle {{ color: {MUTED}; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
    background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 5px;
    padding: 3px 6px; min-height: 22px; selection-background-color: {ACCENT};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {MUTED}; background: {PANEL}; }}
*[invalid="true"] {{ border: 1px solid {RED}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: {PANEL_2}; border: 1px solid {BORDER}; selection-background-color: {ACCENT}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}

QPushButton {{
    background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 5px 12px; min-height: 22px;
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: #5d6573; border-color: #2a2f38; }}
QPushButton[kind="primary"] {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: #6aabff; }}
QPushButton[kind="go"] {{ background: {GREEN}; border-color: {GREEN}; color: #08130d; font-weight: 600; min-height: 30px; }}
QPushButton[kind="go"]:hover {{ background: #45d085; }}
QPushButton[kind="danger"] {{ background: {RED}; border-color: {RED}; color: white; font-weight: 600; min-height: 30px; }}
QPushButton[kind="primary"]:disabled, QPushButton[kind="go"]:disabled, QPushButton[kind="danger"]:disabled {{
    background: {PANEL_2}; border-color: {BORDER}; color: #5d6573;
}}
QPushButton[kind="flat"] {{ background: transparent; border: none; padding: 4px; }}
QPushButton[kind="flat"]:hover {{ background: {PANEL_2}; }}

QCheckBox {{ spacing: 6px; background: transparent; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {BORDER}; border-radius: 3px; background: {PANEL_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QCheckBox:disabled {{ color: {MUTED}; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 6px; top: -1px; background: {PANEL}; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 7px 16px; border: none;
    border-bottom: 2px solid transparent; margin-right: 2px;
}}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QStatusBar {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}
QStatusBar::item {{ border: none; }}
QLabel[role="badge"] {{ border-radius: 9px; padding: 2px 10px; font-weight: 600; font-size: 9pt; }}

QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QPlainTextEdit {{ font-family: Consolas, monospace; font-size: 9pt; }}

QTextBrowser, QListWidget {{
    background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px;
}}
QListWidget::item {{ padding: 3px 4px; border-radius: 4px; }}
QListWidget::item:selected {{ background: rgba(76,154,255,0.30); color: {TEXT}; }}
QListWidget::item:hover {{ background: {BORDER}; }}
QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {TEXT}; width: 14px; height: 14px; margin: -6px 0; border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT}; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {BORDER}; }}
QProgressBar {{ border: 1px solid {BORDER}; border-radius: 4px; background: {PANEL_2}; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
"""

BADGE_STYLES = {
    "ok": f"background: rgba(47,191,113,0.18); color: {GREEN};",
    "warn": f"background: rgba(245,165,36,0.18); color: {AMBER};",
    "bad": f"background: rgba(229,72,77,0.20); color: {RED};",
    "info": f"background: rgba(76,154,255,0.18); color: {ACCENT};",
    "muted": f"background: {PANEL_2}; color: {MUTED};",
}


def apply(app) -> None:
    """Paleta escura para TODOS os widgets (inclusive caixas de mensagem e diálogos),
    para nunca haver texto claro sobre fundo claro."""
    from PySide6.QtGui import QColor, QPalette

    pal = QPalette()
    roles = {
        QPalette.Window: PANEL, QPalette.WindowText: TEXT, QPalette.Base: PANEL_2,
        QPalette.AlternateBase: PANEL, QPalette.ToolTipBase: PANEL_2, QPalette.ToolTipText: TEXT,
        QPalette.PlaceholderText: MUTED, QPalette.Text: TEXT, QPalette.Button: PANEL_2,
        QPalette.ButtonText: TEXT, QPalette.BrightText: "#ffffff", QPalette.Link: ACCENT,
        QPalette.Highlight: ACCENT, QPalette.HighlightedText: "#ffffff",
    }
    for role, color in roles.items():
        pal.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor("#5d6573"))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
    configure_pyqtgraph()


def configure_pyqtgraph():
    import pyqtgraph as pg

    pg.setConfigOptions(antialias=True, background=PANEL, foreground=MUTED)
