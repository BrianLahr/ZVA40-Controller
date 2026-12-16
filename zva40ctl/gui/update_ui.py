"""Interface da atualização automática: aviso, diálogo de configurações e download."""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QProgressDialog, QPushButton, QVBoxLayout,
)

from .. import APP_NAME, __version__, updater
from . import theme
from .i18n import TEXTS

TEXTS["pt"].update({
    "upd_button": "Atualizações",
    "upd_available": "Nova versão {v} disponível (você está na {cur}).",
    "upd_now": "Atualizar agora",
    "upd_notes": "Novidades",
    "upd_skip": "Pular esta versão",
    "upd_later": "Depois",
    "upd_title": "Atualizações",
    "upd_current": "Versão instalada: {v}",
    "upd_feed": "Canal de atualização (URL ou pasta)",
    "upd_feed_tip": ("URL do latest.json (ex.: último release de um repositório público no GitHub) "
                     "ou pasta local/de rede que contenha o latest.json."),
    "upd_auto": "Verificar automaticamente ao abrir o programa",
    "upd_check_now": "Verificar agora",
    "upd_checking": "Verificando…",
    "upd_uptodate": "Você já está na versão mais recente ({v}).",
    "upd_check_failed": "Não foi possível verificar atualizações:\n{e}",
    "upd_busy": "Termine a medição contínua antes de atualizar.",
    "upd_confirm": ("Atualizar para a versão {v}?\n\nO instalador será baixado e conferido, "
                    "o programa vai fechar (o VNA é desconectado com segurança) e abrir de novo "
                    "já atualizado. O Windows pode pedir permissão de administrador."),
    "upd_downloading": "Baixando a versão {v}…",
    "upd_cancel": "Cancelar",
    "upd_failed": "A atualização falhou:\n{e}",
    "upd_reset": "Padrão",
})
TEXTS["en"].update({
    "upd_button": "Updates",
    "upd_available": "Version {v} is available (you have {cur}).",
    "upd_now": "Update now",
    "upd_notes": "What's new",
    "upd_skip": "Skip this version",
    "upd_later": "Later",
    "upd_title": "Updates",
    "upd_current": "Installed version: {v}",
    "upd_feed": "Update channel (URL or folder)",
    "upd_feed_tip": ("URL of latest.json (e.g. latest release of a public GitHub repository) "
                     "or a local/network folder that contains latest.json."),
    "upd_auto": "Check automatically when the program starts",
    "upd_check_now": "Check now",
    "upd_checking": "Checking…",
    "upd_uptodate": "You already have the latest version ({v}).",
    "upd_check_failed": "Could not check for updates:\n{e}",
    "upd_busy": "Finish the continuous measurement before updating.",
    "upd_confirm": ("Update to version {v}?\n\nThe installer will be downloaded and verified, the "
                    "program will close (the VNA is disconnected safely) and reopen already "
                    "updated. Windows may ask for administrator permission."),
    "upd_downloading": "Downloading version {v}…",
    "upd_cancel": "Cancel",
    "upd_failed": "The update failed:\n{e}",
    "upd_reset": "Default",
})

CHECK_EVERY_S = 6 * 3600


class _CheckThread(QThread):
    finished_ok = Signal(object)   # UpdateInfo | None
    failed = Signal(str)

    def __init__(self, feed: str):
        super().__init__()
        self.feed = feed

    def run(self):
        try:
            self.finished_ok.emit(updater.check(self.feed))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class _DownloadThread(QThread):
    progress = Signal(int, int)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, info):
        super().__init__()
        self.info = info
        self.cancel = threading.Event()

    def run(self):
        try:
            path = updater.download(self.info, progress=lambda d, t: self.progress.emit(d, t),
                                    cancel=self.cancel)
            self.done.emit(path)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class UpdateBanner(QFrame):
    def __init__(self, tr):
        super().__init__()
        self.tr = tr
        self.setStyleSheet(f"QFrame {{ background: rgba(76,154,255,0.14); border: 1px solid {theme.ACCENT};"
                           f" border-radius: 6px; }} QLabel {{ border: none; background: transparent; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 6, 4)
        self.label = QLabel()
        self.btn_now = QPushButton()
        self.btn_now.setProperty("kind", "primary")
        self.btn_notes = QPushButton()
        self.btn_skip = QPushButton()
        self.btn_later = QPushButton()
        for b in (self.btn_notes, self.btn_skip, self.btn_later):
            b.setProperty("kind", "flat")
        lay.addWidget(self.label, 1)
        for b in (self.btn_notes, self.btn_skip, self.btn_later, self.btn_now):
            lay.addWidget(b)
        self.info = None
        tr.bind(self.retranslate)
        self.hide()

    def retranslate(self):
        self.btn_now.setText(self.tr("upd_now"))
        self.btn_notes.setText(self.tr("upd_notes"))
        self.btn_skip.setText(self.tr("upd_skip"))
        self.btn_later.setText(self.tr("upd_later"))
        if self.info:
            self.label.setText(self.tr("upd_available", v=self.info.version, cur=__version__))

    def show_info(self, info):
        self.info = info
        self.retranslate()
        self.show()


class UpdateDialog(QDialog):
    def __init__(self, ctl: "UpdateController"):
        super().__init__(ctl.window)
        tr = ctl.tr
        self.ctl = ctl
        self.setWindowTitle(tr("upd_title"))
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr("upd_current", v=__version__)))
        lay.addSpacing(6)
        lay.addWidget(QLabel(tr("upd_feed")))
        row = QHBoxLayout()
        self.edit_feed = QLineEdit(ctl.feed())
        self.edit_feed.setToolTip(tr("upd_feed_tip"))
        reset = QPushButton(tr("upd_reset"))
        reset.clicked.connect(lambda: self.edit_feed.setText(updater.DEFAULT_FEED))
        row.addWidget(self.edit_feed, 1)
        row.addWidget(reset)
        lay.addLayout(row)
        hint = QLabel(tr("upd_feed_tip"), wordWrap=True)
        hint.setProperty("role", "hint")
        lay.addWidget(hint)
        self.chk_auto = QCheckBox(tr("upd_auto"))
        self.chk_auto.setChecked(ctl.auto_enabled())
        lay.addWidget(self.chk_auto)
        self.status = QLabel(wordWrap=True)
        lay.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.btn_check = buttons.addButton(tr("upd_check_now"), QDialogButtonBox.ActionRole)
        self.btn_check.setProperty("kind", "primary")
        self.btn_check.clicked.connect(self.check_now)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.finished.connect(self.save)

    def save(self, *_):
        s = self.ctl.settings
        feed = self.edit_feed.text().strip()
        s.setValue("update_feed", "" if feed == updater.DEFAULT_FEED else feed)
        s.setValue("update_auto", self.chk_auto.isChecked())

    def check_now(self):
        self.save()
        self.status.setText(self.ctl.tr("upd_checking"))
        self.btn_check.setEnabled(False)
        self.ctl.check(manual=True, on_done=self._done)

    def _done(self, text: str):
        self.status.setText(text)
        self.btn_check.setEnabled(True)


class UpdateController(QObject):
    """Liga a atualização à janela principal."""

    def __init__(self, window, settings, tr, banner: UpdateBanner):
        super().__init__(window)
        self.window = window
        self.settings = settings
        self.tr = tr
        self.banner = banner
        self._threads = []
        banner.btn_now.clicked.connect(lambda: self.start_update(banner.info))
        banner.btn_notes.clicked.connect(lambda: self.show_notes(banner.info))
        banner.btn_skip.clicked.connect(self.skip)
        banner.btn_later.clicked.connect(banner.hide)

    # ------------------------------------------------------------ config
    def feed(self) -> str:
        return updater.feed_from_env(str(self.settings.value("update_feed", "") or ""))

    def auto_enabled(self) -> bool:
        return str(self.settings.value("update_auto", True)).lower() in ("true", "1")

    # ------------------------------------------------------------ verificação
    def auto_check(self):
        if not self.auto_enabled():
            return
        last = float(self.settings.value("update_last_check", 0) or 0)
        if time.time() - last < CHECK_EVERY_S:
            cached = self.settings.value("update_pending")
            if cached and updater.is_newer(str(cached)):
                self.check(manual=False)
            return
        self.check(manual=False)

    def check(self, manual: bool, on_done=None):
        t = _CheckThread(self.feed())
        self._threads.append(t)

        def ok(info):
            self.settings.setValue("update_last_check", time.time())
            if info is None:
                self.settings.remove("update_pending")
                msg = self.tr("upd_uptodate", v=__version__)
            else:
                self.settings.setValue("update_pending", info.version)
                skipped = str(self.settings.value("update_skip", "")) == info.version
                if manual or not skipped:
                    self.banner.show_info(info)
                msg = self.tr("upd_available", v=info.version, cur=__version__)
            self.window.append_log("info", msg)
            if on_done:
                on_done(msg)

        def fail(err):
            self.window.append_log("warn" if manual else "info",
                                   "Atualizações: " + err)
            if on_done:
                on_done(self.tr("upd_check_failed", e=err))

        t.finished_ok.connect(ok)
        t.failed.connect(fail)
        t.finished.connect(lambda: self._threads.remove(t))
        t.start()

    def open_dialog(self):
        UpdateDialog(self).exec()

    def show_notes(self, info):
        if not info:
            return
        dlg = QDialog(self.window)
        dlg.setWindowTitle(f"{APP_NAME} {info.version}")
        dlg.resize(560, 420)
        lay = QVBoxLayout(dlg)
        txt = QPlainTextEdit(readOnly=True)
        txt.setPlainText(info.notes or "—")
        lay.addWidget(txt)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def skip(self):
        if self.banner.info:
            self.settings.setValue("update_skip", self.banner.info.version)
        self.banner.hide()

    # ------------------------------------------------------------ atualização
    def start_update(self, info):
        if info is None:
            return
        w = self.window
        if w.is_continuous or w.is_busy:
            QMessageBox.information(w, APP_NAME, self.tr("upd_busy"))
            return
        if QMessageBox.question(w, APP_NAME, self.tr("upd_confirm", v=info.version),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        dlg = QProgressDialog(self.tr("upd_downloading", v=info.version), self.tr("upd_cancel"),
                              0, 1000, w)
        dlg.setWindowTitle(APP_NAME)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setValue(0)
        t = _DownloadThread(info)
        self._threads.append(t)

        def prog(done, total):
            if total:
                dlg.setValue(int(done * 1000 / total))
                dlg.setLabelText(self.tr("upd_downloading", v=info.version)
                                 + f"\n{done / 1e6:.1f} / {total / 1e6:.1f} MB")

        def done(path):
            dlg.reset()
            w.append_log("info", f"Instalador conferido (SHA-256 ok): {path}")
            try:
                updater.launch_installer(path, relaunch=True)
            except updater.UpdateError as e:
                QMessageBox.critical(w, APP_NAME, self.tr("upd_failed", e=e))
                return
            w.updating = True
            QTimer.singleShot(0, w.close)

        def fail(err):
            dlg.reset()
            if "cancelado" not in err:
                QMessageBox.critical(w, APP_NAME, self.tr("upd_failed", e=err))

        t.progress.connect(prog)
        t.done.connect(done)
        t.failed.connect(fail)
        t.finished.connect(lambda: self._threads.remove(t))
        dlg.canceled.connect(t.cancel.set)
        t.start()
