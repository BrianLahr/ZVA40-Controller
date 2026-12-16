"""Ponto de entrada da aplicação."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys

from . import APP_NAME, __version__  # noqa: F401  (define QT_API antes do Qt)


def _log_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "ZVA40Controller", "logs")
    os.makedirs(d, exist_ok=True)
    return d


def setup_logging() -> str:
    path = os.path.join(_log_dir(), "zva40controller.log")
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(handler)
    for noisy in ("pyvisa", "PIL", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.INFO)
    return path


def visa_available() -> bool:
    try:
        import pyvisa

        pyvisa.ResourceManager().list_resources()
        return True
    except Exception as e:  # noqa: BLE001
        logging.getLogger(__name__).warning("VISA indisponível: %s", e)
        return False


def warn_visa_missing(parent, tr) -> None:
    from PySide6.QtWidgets import QMessageBox

    QMessageBox.warning(parent, APP_NAME, tr("visa_missing"))


def main() -> int:

    setup_logging()
    log = logging.getLogger(__name__)
    log.info("Iniciando %s %s", APP_NAME, __version__)

    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtGui import QColor, QPixmap
    from PySide6.QtWidgets import QApplication, QSplashScreen

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("ZVA40Controller")
    app.setStyle("Fusion")

    if "--viewer" in sys.argv[1:]:
        return run_viewer(app)

    from .updater import SingleInstance

    instance = SingleInstance()
    if instance.already_running:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.information(None, APP_NAME, "O ZVA40 Controller já está aberto.\n"
                                "The ZVA40 Controller is already running.")
        return 0

    from .gui import theme
    from .gui.main_window import MainWindow, resource_path

    theme.apply(app)

    splash = None
    pix = QPixmap(resource_path("assets/splash_ZVA40.png"))
    if not pix.isNull():
        splash = QSplashScreen(pix.scaledToWidth(640, Qt.SmoothTransformation), Qt.WindowStaysOnTopHint)
        splash.show()
        splash.showMessage(f"v{__version__}", Qt.AlignBottom | Qt.AlignRight, QColor("white"))
        app.processEvents()

    settings = QSettings("ZVA40Controller", "ZVA40Controller")
    win = MainWindow(settings)
    if not visa_available():
        if splash:
            splash.close()
        warn_visa_missing(win, win.tr)
    win.showMaximized()
    if splash:
        splash.finish(win)
    rc = app.exec()
    instance.release()
    return rc


def run_viewer(app) -> int:
    """Só o visualizador de sessões (atalho próprio no menu Iniciar).

    Não usa a trava de instância única: dá para rever sessões com o programa de
    medição aberto, ou num computador sem o VNA.
    """
    from PySide6.QtCore import QSettings

    from .gui import theme
    from .gui.i18n import Translator
    from .gui.session_viewer import SessionViewer
    from .storage.reader import list_sessions

    from .updater import VIEWER_MUTEX_NAME, SingleInstance

    # não impede abrir vários, mas deixa o instalador saber que o programa está em uso
    marker = SingleInstance(VIEWER_MUTEX_NAME)
    theme.apply(app)
    settings = QSettings("ZVA40Controller", "ZVA40Controller")
    tr = Translator(str(settings.value("lang", "pt")))
    viewer = SessionViewer(tr, settings)
    viewer.show()
    args = [a for a in sys.argv[1:] if a != "--viewer"]
    folder = args[0] if args else None
    if folder is None:
        recent = list_sessions(viewer.base_dir())
        folder = recent[0] if recent else None
    if folder:
        viewer.open_session(folder)
    rc = app.exec()
    marker.release()
    return rc


if __name__ == "__main__":
    sys.exit(main())
