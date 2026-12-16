"""Janela principal."""

from __future__ import annotations

import os
import re
import sys
import time
from datetime import datetime

from PySide6.QtCore import QMetaObject, QObject, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QStatusBar, QTabWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__
from ..acquisition.scheduler import AdaptiveConfig
from ..acquisition.serial_monitor import SIM_PORT, Reading, SerialTemperatureMonitor
from ..acquisition.temperature import TemperatureConfig, port_from_label, serial_ports
from ..acquisition.worker import AcquisitionSettings, InstrumentWorker
from ..driver import SIM_ADDRESS
from ..models import CalInfo, SweepConfig
from ..storage.writer import save_curves
from . import theme
from .i18n import Translator
from .plots import EvolutionView, MapView, SpectrumView
from .update_ui import UpdateBanner, UpdateController

IFBW_VALUES = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1e3, 2e3, 5e3, 10e3, 20e3, 50e3,
               100e3, 200e3, 500e3, 1e6]


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
    return os.path.join(base, rel)


def icon(name: str, color: str = theme.TEXT) -> QIcon:
    try:
        import qtawesome as qta

        return qta.icon(name, color=color)
    except Exception:
        return QIcon()


def fmt_hz(v: float) -> str:
    for unit, k in (("MHz", 1e6), ("kHz", 1e3)):
        if v >= k:
            return f"{v / k:g} {unit}"
    return f"{v:g} Hz"


def fmt_duration(s: float) -> str:
    s = int(max(0, s))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def predict_cal(cfg: SweepConfig, cal: CalInfo | None, apply: bool) -> CalInfo | None:
    """Estado que a calibração vai ter com cfg aplicado (se a faixa calibrada for conhecida)."""
    if cal is None or not apply or cal.cal_start_hz is None or cal.enabled is False:
        return cal
    same = (abs(cfg.start_hz - cal.cal_start_hz) < 1 and abs(cfg.stop_hz - cal.cal_stop_hz) < 1
            and cfg.points == cal.cal_points)
    if same:
        return CalInfo("ok", True, cal.cal_start_hz, cal.cal_stop_hz, cal.cal_points,
                       "Estímulo igual ao da calibração.")
    if cal.cal_start_hz - 1 <= cfg.start_hz and cfg.stop_hz <= cal.cal_stop_hz + 1:
        return CalInfo("interpolated", True, cal.cal_start_hz, cal.cal_stop_hz, cal.cal_points,
                       "Os ajustes são diferentes da calibração: o VNA vai interpolar a calibração.")
    return CalInfo("off", True, cal.cal_start_hz, cal.cal_stop_hz, cal.cal_points,
                   "Os ajustes saem da faixa calibrada: a correção não vale para essa faixa.")


class _TempBridge(QObject):
    """Leva as leituras da thread da porta serial para a thread da interface."""

    reading = Signal(object)
    state = Signal(str, str)


class MainWindow(QMainWindow):
    sig_list = Signal()
    sig_connect = Signal(str, bool)
    sig_read_vna = Signal()
    sig_read_cal = Signal()
    sig_single = Signal(object)
    sig_continuous = Signal(object)

    def __init__(self, settings: QSettings | None = None):
        super().__init__()
        self.settings = settings or QSettings("ZVA40Controller", "ZVA40Controller")
        self.tr = Translator(str(self.settings.value("lang", "pt")))
        self.is_connected = False
        self.is_busy = False
        self.is_continuous = False
        self.is_stopping = False
        self.closing = False
        self.cal: CalInfo | None = None
        self.session_folder = ""
        self.viewer = None
        self.cont_t0 = 0.0
        self.next_due: float | None = None
        self.n_sweeps = 0
        self.mode = ""
        self.comm = "ok"
        self.updating = False

        self.temp_bridge = _TempBridge()
        self.temp_monitor = SerialTemperatureMonitor(on_reading=self.temp_bridge.reading.emit,
                                                     on_state=self.temp_bridge.state.emit)
        self.temp_state = "closed"
        self._build_worker()
        self.worker.temperature_monitor = self.temp_monitor
        self._build_ui()
        self._load_settings()
        self._wire()
        self.update_state()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_status_line)
        self.timer.start(500)
        self.updates = UpdateController(self, self.settings, self.tr, self.update_banner)
        self.btn_updates.clicked.connect(self.updates.open_dialog)
        QTimer.singleShot(5000, self.updates.auto_check)
        self.sig_list.emit()
        if self.combo_temp.currentData() == "serial" and str(self.settings.value("temp_port", "")):
            QTimer.singleShot(800, self.start_temp_monitor)  # reconecta a porta usada da última vez

    # ================================================================ worker
    def _build_worker(self):
        self.thread_ = QThread(self)
        self.worker = InstrumentWorker()
        self.worker.moveToThread(self.thread_)
        self.sig_list.connect(self.worker.list_resources)
        self.sig_connect.connect(self.worker.connect_instrument)
        self.sig_read_vna.connect(self.worker.read_vna_config)
        self.sig_read_cal.connect(self.worker.read_cal_config)
        self.sig_single.connect(self.worker.measure_single)
        self.sig_continuous.connect(self.worker.run_continuous)
        self.thread_.start()

    # ================================================================ UI
    def _build_ui(self):
        tr = self.tr
        self.setWindowIcon(QIcon(resource_path("assets/icon.ico")))
        self.resize(1440, 900)
        central = QWidget(objectName="central")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------------------------------------------------- barra lateral
        sidebar = QWidget(objectName="sidebar")
        sidebar.setFixedWidth(390)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(10, 10, 10, 10)
        scroll = self.side_scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(4)
        scroll.setWidget(inner)
        side.addWidget(scroll, 1)

        col.addWidget(self._group_instrument())
        col.addWidget(self._group_sweep())
        col.addWidget(self._group_single())
        col.addWidget(self._group_continuous())
        col.addWidget(self._group_temperature())
        col.addWidget(self._group_data())
        col.addStretch()
        # Campos encolhem até a largura da barra (sem cortar à direita).
        for wdg in [w for t in (QAbstractSpinBox, QComboBox, QLineEdit) for w in inner.findChildren(t)]:
            sp = wdg.sizePolicy()
            sp.setHorizontalPolicy(QSizePolicy.Ignored)
            wdg.setSizePolicy(sp)
            wdg.setMinimumWidth(70)

        # botões fixos no rodapé da barra lateral
        self.lbl_block = QLabel(wordWrap=True)
        self.lbl_block.setProperty("role", "error")
        side.addWidget(self.lbl_block)
        self.btn_cont = QPushButton()
        self.btn_cont.setProperty("kind", "go")
        self.btn_cont.setIconSize(QSize(18, 18))
        side.addWidget(self.btn_cont)
        open_row = QHBoxLayout()
        self.btn_open = QPushButton(icon=icon("mdi6.folder-open-outline"))
        self.btn_review = QPushButton(icon=icon("mdi6.play-box-multiple-outline"))
        open_row.addWidget(self.btn_open, 1)
        open_row.addWidget(self.btn_review)
        side.addLayout(open_row)
        tr.bind(lambda: self.btn_open.setText(tr("open_folder")))
        tr.bind(lambda: (self.btn_review.setText(tr("sv_review")),
                         self.btn_review.setToolTip(tr("sv_review_tip"))))
        root.addWidget(sidebar)

        # ---------------------------------------------------------- área principal
        main = QWidget()
        mv = QVBoxLayout(main)
        mv.setContentsMargins(14, 10, 14, 8)
        header = QHBoxLayout()
        title = QLabel(APP_NAME, objectName="title")
        sub = QLabel(f"v{__version__} · Rohde & Schwarz ZVA40", objectName="subtitle")
        header.addWidget(title)
        header.addSpacing(10)
        header.addWidget(sub)
        header.addStretch()
        for lang, img in (("pt", "brasil.png"), ("en", "uk.png")):
            b = QPushButton(icon=QIcon(resource_path(f"assets/{img}")))
            b.setProperty("kind", "flat")
            b.setIconSize(QSize(26, 26))
            b.setFixedSize(36, 32)
            b.clicked.connect(lambda _=False, l=lang: self.set_language(l))
            tr.bind(lambda b=b, l=lang: b.setToolTip(tr(f"lang_{l}")))
            header.addWidget(b)
        self.btn_viewer = QPushButton(icon=icon("mdi6.play-box-multiple-outline"))
        self.btn_viewer.setProperty("kind", "flat")
        tr.bind(lambda: (self.btn_viewer.setText(tr("sv_open")),
                         self.btn_viewer.setToolTip(tr("sv_open_tip"))))
        header.addWidget(self.btn_viewer)
        self.btn_updates = QPushButton(icon=icon("mdi6.update"))
        self.btn_updates.setProperty("kind", "flat")
        tr.bind(lambda: self.btn_updates.setText(tr("upd_button")))
        header.addWidget(self.btn_updates)
        self.btn_about = QPushButton(icon=icon("mdi6.information-outline"))
        self.btn_about.setProperty("kind", "flat")
        tr.bind(lambda: self.btn_about.setText(tr("about")))
        header.addWidget(self.btn_about)
        mv.addLayout(header)
        self.update_banner = UpdateBanner(tr)
        mv.addWidget(self.update_banner)

        self.tabs = QTabWidget()
        self.spectrum = SpectrumView(tr)
        self.evolution = EvolutionView(tr)
        self.mapview = MapView(tr)
        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setMaximumBlockCount(5000)
        log_wrap = QWidget()
        lw = QVBoxLayout(log_wrap)
        lw.setContentsMargins(8, 8, 8, 8)
        lw.addWidget(self.log_view)
        for w, key in ((self.spectrum, "tab_spectrum"), (self.evolution, "tab_evolution"),
                       (self.mapview, "tab_map"), (log_wrap, "tab_log")):
            self.tabs.addTab(w, "")
        tr.bind(lambda: [self.tabs.setTabText(i, tr(k)) for i, k in enumerate(
            ("tab_spectrum", "tab_evolution", "tab_map", "tab_log"))])
        mv.addWidget(self.tabs, 1)

        evbar = QHBoxLayout()
        self.edit_event = QLineEdit()
        self.btn_event = QPushButton(icon=icon("mdi6.flag-outline"))
        tr.bind(lambda: self.edit_event.setPlaceholderText(tr("event_placeholder")))
        tr.bind(lambda: self.btn_event.setText(tr("mark_event")))
        evbar.addWidget(self.edit_event, 1)
        evbar.addWidget(self.btn_event)
        mv.addLayout(evbar)
        root.addWidget(main, 1)

        # ---------------------------------------------------------- barra de status
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.badge_conn = self._badge()
        self.badge_cal = self._badge()
        self.badge_mode = self._badge()
        self.badge_temp = self._badge()
        self.lbl_status = QLabel()
        self.lbl_status.setProperty("role", "hint")
        for w in (self.badge_conn, self.badge_cal, self.badge_mode, self.badge_temp):
            sb.addWidget(w)
        sb.addWidget(self.lbl_status, 1)
        tr.bind(self.update_status_line)
        tr.bind(lambda: self.setWindowTitle(tr("app_title")))

    def _badge(self) -> QLabel:
        b = QLabel()
        b.setProperty("role", "badge")
        return b

    @staticmethod
    def _set_badge(b: QLabel, text: str, kind: str):
        b.setText(text)
        b.setStyleSheet(theme.BADGE_STYLES[kind])

    def _grid(self, title_key: str) -> tuple[QGroupBox, QGridLayout]:
        g = QGroupBox()
        self.tr.bind(lambda: g.setTitle(self.tr(title_key)))
        grid = QGridLayout(g)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        return g, grid

    def _row(self, grid: QGridLayout, key: str | None, widget, label: QLabel | None = None):
        """Uma linha 'rótulo | campo'. key=None ocupa a linha inteira."""
        r = grid.rowCount()
        if key is None and label is None:
            if isinstance(widget, QHBoxLayout):
                grid.addLayout(widget, r, 0, 1, 2)
            else:
                grid.addWidget(widget, r, 0, 1, 2)
            return None
        lbl = label or self._lbl(key)
        grid.addWidget(lbl, r, 0)
        if isinstance(widget, QHBoxLayout):
            grid.addLayout(widget, r, 1)
        else:
            grid.addWidget(widget, r, 1)
        return lbl

    @staticmethod
    def _hbox(*widgets) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setSpacing(6)
        for w in widgets:
            h.addWidget(w, 1)
        return h

    def _lbl(self, key: str) -> QLabel:
        l = QLabel()
        self.tr.bind(lambda: l.setText(self.tr(key)))
        return l

    def _dspin(self, lo, hi, dec, suffix="", step=1.0) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(dec)
        s.setSingleStep(step)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        s.setAlignment(Qt.AlignRight)
        return s

    def _group_instrument(self):
        tr = self.tr
        g, grid = self._grid("grp_instrument")
        self.combo_addr = QComboBox(editable=True)
        self.combo_addr.setInsertPolicy(QComboBox.NoInsert)
        self.btn_refresh = QPushButton(icon=icon("mdi6.refresh"))
        self.btn_refresh.setFixedWidth(34)
        tr.bind(lambda: self.btn_refresh.setToolTip(tr("refresh")))
        self.btn_connect = QPushButton()
        self.btn_connect.setProperty("kind", "primary")
        self.chk_binary = QCheckBox()
        tr.bind(lambda: (self.chk_binary.setText(tr("binary")),
                         self.chk_binary.setToolTip(tr("binary_tip"))))
        self.lbl_idn = QLabel(wordWrap=True)
        self.lbl_idn.setProperty("role", "hint")
        addr = QHBoxLayout()
        addr.addWidget(self.combo_addr, 1)
        addr.addWidget(self.btn_refresh)
        self._row(grid, "address", addr)
        self._row(grid, None, self.chk_binary)
        self._row(grid, None, self.btn_connect)
        self._row(grid, None, self.lbl_idn)
        return g

    def _group_sweep(self):
        tr = self.tr
        g, grid = self._grid("grp_sweep")
        self.chk_use_vna = QCheckBox()
        tr.bind(lambda: (self.chk_use_vna.setText(tr("use_vna")),
                         self.chk_use_vna.setToolTip(tr("use_vna_tip"))))
        self.spin_start = self._dspin(0.01, 40, 6, " GHz", 0.1)
        self.spin_stop = self._dspin(0.01, 40, 6, " GHz", 0.1)
        self.spin_points = QSpinBox()
        self.spin_points.setRange(2, 60001)
        self.spin_points.setAlignment(Qt.AlignRight)
        self.spin_points.setKeyboardTracking(False)
        self.spin_power = self._dspin(-60, 20, 2, " dBm", 1)
        self.combo_ifbw = QComboBox()
        for v in IFBW_VALUES:
            self.combo_ifbw.addItem(fmt_hz(v), v)
        self.btn_read_vna = QPushButton(icon=icon("mdi6.download"))
        self.btn_read_cal = QPushButton(icon=icon("mdi6.target"))
        tr.bind(lambda: (self.btn_read_vna.setText(tr("read_vna")),
                         self.btn_read_cal.setText(tr("read_cal"))))
        self.chk_s11 = QCheckBox("S11")
        self.chk_s21 = QCheckBox("S21")
        self._row(grid, None, self.chk_use_vna)
        self._row(grid, "start", self.spin_start)
        self._row(grid, "stop", self.spin_stop)
        self._row(grid, "points", self.spin_points)
        self._row(grid, "power", self.spin_power)
        self._row(grid, "ifbw", self.combo_ifbw)
        self._row(grid, None, self._hbox(self.btn_read_vna, self.btn_read_cal))
        params = QHBoxLayout()
        params.addWidget(self.chk_s11)
        params.addSpacing(12)
        params.addWidget(self.chk_s21)
        params.addStretch()
        self._row(grid, "params", params)
        return g

    def _group_single(self):
        tr = self.tr
        g, grid = self._grid("grp_single")
        self.edit_label = QLineEdit()
        self.btn_measure = QPushButton(icon=icon("mdi6.play", "white"))
        self.btn_measure.setProperty("kind", "primary")
        self.chk_hold = QCheckBox()
        self.btn_save = QPushButton(icon=icon("mdi6.content-save-outline"))
        self.btn_clear = QPushButton(icon=icon("mdi6.delete-outline"))
        tr.bind(lambda: (self.btn_measure.setText(tr("measure")), self.chk_hold.setText(tr("hold")),
                         self.btn_save.setText(tr("save_curves")),
                         self.btn_clear.setText(tr("clear_curves"))))
        self._row(grid, "label", self.edit_label)
        self._row(grid, None, self.chk_hold)
        self._row(grid, None, self.btn_measure)
        self._row(grid, None, self._hbox(self.btn_save, self.btn_clear))
        return g

    def _group_continuous(self):
        tr = self.tr
        g, grid = self._grid("grp_cont")
        self.spin_interval = self._dspin(1, 86400, 1, " s", 10)
        self.chk_adaptive = QCheckBox()
        tr.bind(lambda: (self.chk_adaptive.setText(tr("adaptive")),
                         self.chk_adaptive.setToolTip(tr("adaptive_tip"))))
        self.spin_fast = self._dspin(1, 3600, 1, " s", 1)
        self.spin_df = self._dspin(0.001, 10000, 3, " MHz", 0.5)
        self.spin_ddb = self._dspin(0.01, 60, 2, " dB", 0.1)
        self.spin_calm = QSpinBox()
        self.spin_calm.setRange(1, 1000)
        self.spin_calm.setAlignment(Qt.AlignRight)
        self.combo_track = QComboBox()
        self.combo_track.addItems(["S21", "S11"])
        self.combo_kind = {}
        self._row(grid, "interval", self.spin_interval)
        for p, default in (("S11", "max"), ("S21", "min")):
            c = QComboBox()
            c.addItem("", "min")
            c.addItem("", "max")
            c.setCurrentIndex(0 if default == "min" else 1)
            self.combo_kind[p] = c
            lbl = QLabel()
            tr.bind(lambda lbl=lbl, p=p: lbl.setText(f"{tr('res_kind')} {p}"))
            self._row(grid, None, c, label=lbl)
        tr.bind(lambda: [(c.setItemText(0, tr("kind_min")), c.setItemText(1, tr("kind_max")))
                         for c in self.combo_kind.values()])
        self._row(grid, None, self.chk_adaptive)
        self._row(grid, "track", self.combo_track)
        self._row(grid, "fast_interval", self.spin_fast)
        self._row(grid, "delta_f", self.spin_df)
        self._row(grid, "delta_db", self.spin_ddb)
        self._row(grid, "calm", self.spin_calm)
        return g

    def _group_temperature(self):
        tr = self.tr
        g, grid = self._grid("grp_temp")
        self.combo_temp = QComboBox()
        for val in ("none", "manual", "serial"):
            self.combo_temp.addItem("", val)
        tr.bind(lambda: [self.combo_temp.setItemText(i, tr(k)) for i, k in enumerate(
            ("temp_none", "temp_manual", "temp_serial"))])
        self.spin_temp = self._dspin(-80, 200, 2, " °C", 0.1)
        self.combo_port = QComboBox(editable=True)
        self.combo_baud = QComboBox()
        for b in (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200):
            self.combo_baud.addItem(str(b), b)
        self.btn_temp_port = QPushButton()
        self.lbl_temp_live = QLabel()
        self.lbl_temp_live.setProperty("role", "hint")
        self.lbl_temp_live.setWordWrap(True)
        tr.bind(lambda: self.combo_temp.setItemData(2, tr("temp_serial_tip"), Qt.ToolTipRole))
        self._row(grid, "temp_source", self.combo_temp)
        self.lbl_temp_value = self._row(grid, "temp_value", self.spin_temp)
        self.serial_widgets = []
        self.btn_port_refresh = QPushButton(icon=icon("mdi6.refresh"))
        self.btn_port_refresh.setFixedWidth(34)
        tr.bind(lambda: self.btn_port_refresh.setToolTip(tr("temp_port_refresh")))
        port_row = QHBoxLayout()
        port_row.setSpacing(6)
        port_row.addWidget(self.combo_port, 1)
        port_row.addWidget(self.btn_port_refresh)
        self.serial_widgets += [self._row(grid, "temp_port", port_row), self.combo_port,
                                self.btn_port_refresh]
        self.serial_widgets += [self._row(grid, "temp_baud", self.combo_baud), self.combo_baud]
        self._row(grid, None, self.btn_temp_port)
        self._row(grid, None, self.lbl_temp_live)
        self.serial_widgets += [self.btn_temp_port, self.lbl_temp_live]
        return g

    def _group_data(self):
        tr = self.tr
        g, grid = self._grid("grp_data")
        self.edit_folder = QLineEdit()
        self.btn_browse = QPushButton(icon=icon("mdi6.folder-outline"))
        self.btn_browse.setFixedWidth(34)
        tr.bind(lambda: self.btn_browse.setToolTip(tr("browse")))
        self.edit_session = QLineEdit()
        self.edit_notes = QLineEdit()
        folder = QHBoxLayout()
        folder.addWidget(self.edit_folder, 1)
        folder.addWidget(self.btn_browse)
        self._row(grid, "folder", folder)
        self._row(grid, "session", self.edit_session)
        self._row(grid, "notes", self.edit_notes)
        return g

    # ================================================================ ligações
    def _wire(self):
        w = self.worker
        w.resources_listed.connect(self.on_resources)
        w.connected.connect(self.on_connected)
        w.disconnected.connect(self.on_disconnected)
        w.config_read.connect(self.on_config)
        w.cal_status.connect(self.on_cal)
        w.comm_state.connect(self.on_comm)
        w.busy.connect(self.on_busy)
        w.single_done.connect(self.on_single)
        w.sweep_done.connect(self.on_sweep)
        w.continuous_started.connect(self.on_cont_started)
        w.continuous_finished.connect(self.on_cont_finished)
        w.next_sweep.connect(self.on_next)
        w.log_msg.connect(self.append_log)
        w.error.connect(self.on_error)

        self.btn_refresh.clicked.connect(self.sig_list.emit)
        self.btn_connect.clicked.connect(self.toggle_connection)
        self.btn_read_vna.clicked.connect(self.sig_read_vna.emit)
        self.btn_read_cal.clicked.connect(self.sig_read_cal.emit)
        self.btn_measure.clicked.connect(self.measure_single)
        self.btn_save.clicked.connect(self.save_curves)
        self.btn_clear.clicked.connect(self.spectrum.clear)
        self.btn_cont.clicked.connect(self.toggle_continuous)
        self.btn_open.clicked.connect(self.open_session_folder)
        self.btn_review.clicked.connect(lambda: self.show_viewer(self.session_folder))
        self.btn_viewer.clicked.connect(lambda: self.show_viewer(None))
        self.btn_browse.clicked.connect(self.browse_folder)
        self.btn_about.clicked.connect(self.show_about)
        self.btn_event.clicked.connect(self.mark_event)
        self.edit_event.returnPressed.connect(self.mark_event)
        self.spin_temp.valueChanged.connect(self._push_manual_temp)
        self.combo_temp.currentIndexChanged.connect(self._push_manual_temp)
        self.combo_track.currentTextChanged.connect(lambda p: self.mapview.reset(p))
        self.btn_temp_port.clicked.connect(self.toggle_temp_monitor)
        self.btn_port_refresh.clicked.connect(self.refresh_serial_ports)
        self.temp_bridge.reading.connect(self.on_temp_reading)
        self.temp_bridge.state.connect(self.on_temp_state)

        for sig in (self.chk_use_vna.toggled, self.chk_adaptive.toggled, self.chk_s11.toggled,
                    self.chk_s21.toggled, self.spin_start.valueChanged, self.spin_stop.valueChanged,
                    self.edit_folder.textChanged, self.combo_temp.currentIndexChanged):
            sig.connect(self.update_state)

    # ================================================================ estado
    def sweep_config(self) -> SweepConfig:
        return SweepConfig(start_hz=round(self.spin_start.value() * 1e9, 3),
                           stop_hz=round(self.spin_stop.value() * 1e9, 3),
                           points=self.spin_points.value(), power_dbm=self.spin_power.value(),
                           ifbw_hz=float(self.combo_ifbw.currentData()))

    def params(self) -> tuple[str, ...]:
        return tuple(p for p, c in (("S11", self.chk_s11), ("S21", self.chk_s21)) if c.isChecked())

    def problems(self, continuous: bool) -> list[str]:
        tr = self.tr
        out = []
        if not self.is_connected:
            out.append(tr("err_not_connected"))
        if not self.chk_use_vna.isChecked() and self.spin_start.value() >= self.spin_stop.value():
            out.append(tr("err_start_stop"))
        if not self.params():
            out.append(tr("err_params"))
        if continuous and not self.edit_folder.text().strip():
            out.append(tr("err_folder"))
        if continuous and self.combo_temp.currentData() == "serial" and not self.temp_monitor.running:
            out.append(tr("err_temp_port"))
        return out

    def update_state(self, *_):
        idle = not self.is_busy and not self.is_continuous
        connected = self.is_connected
        editable_sweep = idle and not self.chk_use_vna.isChecked()

        self.combo_addr.setEnabled(not connected and idle)
        self.btn_refresh.setEnabled(not connected and idle)
        self.chk_binary.setEnabled(not connected and idle)
        self.btn_connect.setEnabled(idle)
        self.btn_connect.setText(self.tr("disconnect") if connected else self.tr("connect"))
        self.btn_connect.setIcon(icon("mdi6.lan-disconnect" if connected else "mdi6.lan-connect", "white"))

        self.chk_use_vna.setEnabled(idle)
        for wdg in (self.spin_start, self.spin_stop, self.spin_points, self.spin_power, self.combo_ifbw):
            wdg.setEnabled(editable_sweep)
        self.btn_read_vna.setEnabled(idle and connected)
        self.btn_read_cal.setEnabled(idle and connected)
        self.chk_s11.setEnabled(idle)
        self.chk_s21.setEnabled(idle)

        bad_range = not self.chk_use_vna.isChecked() and self.spin_start.value() >= self.spin_stop.value()
        for wdg in (self.spin_start, self.spin_stop):
            wdg.setProperty("invalid", bad_range)
            wdg.style().unpolish(wdg)
            wdg.style().polish(wdg)

        single_ok = not self.problems(False)
        self.btn_measure.setEnabled(idle and single_ok)
        self.edit_label.setEnabled(idle)

        for wdg in (self.spin_interval, self.chk_adaptive, *self.combo_kind.values()):
            wdg.setEnabled(not self.is_continuous)
        adaptive_on = self.chk_adaptive.isChecked() and not self.is_continuous
        for wdg in (self.combo_track, self.spin_fast, self.spin_df, self.spin_ddb, self.spin_calm):
            wdg.setEnabled(adaptive_on)

        src = self.combo_temp.currentData()
        self.spin_temp.setVisible(src == "manual")
        self.lbl_temp_value.setVisible(src == "manual")
        mon = self.temp_monitor.running
        for wdg in self.serial_widgets:
            wdg.setVisible(src == "serial")
        for wdg in (self.combo_port, self.combo_baud, self.btn_port_refresh):
            wdg.setEnabled(not mon)
        # durante a sessão a porta não pode ser desligada (a temperatura está sendo gravada)
        self.btn_temp_port.setEnabled(not (self.is_continuous and mon))
        self.btn_temp_port.setText(self.tr("temp_disconnect") if mon else self.tr("temp_connect"))
        self.btn_temp_port.setIcon(icon("mdi6.usb-port"))
        self.combo_temp.setEnabled(not self.is_continuous and not mon)

        for wdg in (self.edit_folder, self.btn_browse, self.edit_session, self.edit_notes):
            wdg.setEnabled(not self.is_continuous)

        if self.is_continuous:
            self.btn_cont.setText(self.tr("stopping") if self.is_stopping else self.tr("stop_cont"))
            self.btn_cont.setProperty("kind", "danger")
            self.btn_cont.setIcon(icon("mdi6.stop", "white"))
            self.btn_cont.setEnabled(not self.is_stopping)
            self.lbl_block.setText("")
        else:
            probs = self.problems(True)
            self.btn_cont.setText(self.tr("start_cont"))
            self.btn_cont.setProperty("kind", "go")
            self.btn_cont.setIcon(icon("mdi6.play", "#08130d"))
            self.btn_cont.setEnabled(idle and not probs)
            self.lbl_block.setText(" · ".join(probs) if (connected and probs) else "")
        self.btn_cont.style().unpolish(self.btn_cont)
        self.btn_cont.style().polish(self.btn_cont)

        self.btn_open.setEnabled(bool(self.session_folder))
        self.btn_review.setEnabled(bool(self.session_folder))
        self.edit_event.setEnabled(self.is_continuous)
        self.btn_event.setEnabled(self.is_continuous)
        self.update_status_line()

    def update_status_line(self):
        tr = self.tr
        if not hasattr(self, "badge_conn"):
            return
        if self.is_connected:
            sim = self.combo_addr.currentText().upper().startswith("SIM")
            self._set_badge(self.badge_conn, tr("st_sim") if sim else tr("st_connected"),
                            "info" if sim else "ok")
        else:
            self._set_badge(self.badge_conn, tr("st_disconnected"), "muted")

        cal = self.cal
        if not self.is_connected or cal is None:
            self.badge_cal.hide()
        else:
            self.badge_cal.show()
            key, kind = {"ok": ("st_cal_ok", "ok"), "interpolated": ("st_cal_interp", "warn"),
                         "off": ("st_cal_off", "bad"), "on_unverified": ("st_cal_on_unv", "ok"),
                         }.get(cal.status, ("st_cal_unknown", "warn"))
            self._set_badge(self.badge_cal, tr(key), kind)
            self.badge_cal.setToolTip(cal.detail)

        if self.comm == "lost":
            self._set_badge(self.badge_mode, tr("st_lost"), "bad")
        elif self.comm == "retrying":
            self._set_badge(self.badge_mode, tr("st_retrying"), "warn")
        elif self.is_continuous:
            fast = self.mode == "fast"
            self._set_badge(self.badge_mode, tr("st_fast") if fast else tr("st_normal"),
                            "warn" if fast else "info")
        elif self.is_busy:
            self._set_badge(self.badge_mode, tr("st_busy"), "info")
        else:
            self._set_badge(self.badge_mode, tr("st_idle"), "muted")

        self._update_temp_badge()

        parts = []
        if self.is_continuous:
            parts.append(tr("st_sweeps", n=self.n_sweeps))
            parts.append(tr("st_elapsed", t=fmt_duration(time.time() - self.cont_t0)))
            if self.next_due:
                parts.append(tr("st_next", s=fmt_duration(self.next_due - time.time())))
        if self.session_folder:
            parts.append(os.path.basename(self.session_folder))
        self.lbl_status.setText("   ·   ".join(parts))
        self.lbl_status.setToolTip(self.session_folder)

    # ================================================================ ações
    def toggle_connection(self):
        if self.is_connected:
            QMetaObject.invokeMethod(self.worker, "disconnect_instrument", Qt.QueuedConnection)
            return
        addr = self.combo_addr.currentText().strip()
        addr = SIM_ADDRESS if addr.upper().startswith("SIM") else addr
        if not addr:
            return
        self.settings.setValue("address", addr)
        self.sig_connect.emit(addr, self.chk_binary.isChecked())

    def build_settings(self) -> AcquisitionSettings:
        return AcquisitionSettings(
            sweep=self.sweep_config(),
            apply_to_instrument=not self.chk_use_vna.isChecked(),
            params=self.params(),
            adaptive=AdaptiveConfig(
                enabled=self.chk_adaptive.isChecked(),
                normal_interval_s=self.spin_interval.value(),
                fast_interval_s=min(self.spin_fast.value(), self.spin_interval.value()),
                delta_freq_hz=self.spin_df.value() * 1e6,
                delta_level_db=self.spin_ddb.value(),
                calm_sweeps=self.spin_calm.value()),
            track_param=self.combo_track.currentText(),
            track_kinds={p: c.currentData() for p, c in self.combo_kind.items()},
            out_dir=self.edit_folder.text().strip(),
            session_name=self.edit_session.text().strip() or "sessao",
            notes=self.edit_notes.text().strip(),
            temperature=TemperatureConfig(
                source=self.combo_temp.currentData(),
                serial_port=self.temp_port(),
                baudrate=int(self.combo_baud.currentData())),
            label=self.edit_label.text().strip(),
        )

    def confirm_calibration(self, s: AcquisitionSettings) -> bool:
        pred = predict_cal(s.sweep, self.cal, s.apply_to_instrument)
        if pred is None or pred.status not in ("off", "interpolated"):
            return True
        ans = QMessageBox.warning(self, self.tr("cal_warn_title"),
                                  self.tr("cal_warn", detail=pred.detail),
                                  QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return ans == QMessageBox.Yes

    def measure_single(self):
        if self.problems(False):
            return
        s = self.build_settings()
        if not self.confirm_calibration(s):
            return
        self._save_settings()
        self._push_manual_temp()
        self.sig_single.emit(s)

    def toggle_continuous(self):
        if self.is_continuous:
            self.is_stopping = True
            self.worker.request_stop()
            self.update_state()
            return
        if self.problems(True):
            return
        s = self.build_settings()
        if not self.confirm_calibration(s):
            return
        try:
            os.makedirs(s.out_dir, exist_ok=True)
        except OSError as e:
            self.on_error(str(e))
            return
        self._save_settings()
        self._push_manual_temp()
        self.evolution.reset()
        self.mapview.reset(s.track_param)
        self.spectrum.clear()
        self.n_sweeps = 0
        self.mode = "normal"
        self.next_due = None
        self.is_continuous = True
        self.is_stopping = False
        self.cont_t0 = time.time()
        self.update_state()
        self.tabs.setCurrentWidget(self.evolution)
        self.sig_continuous.emit(s)

    def mark_event(self):
        if not self.is_continuous:
            return
        text = self.edit_event.text().strip() or "evento"
        self.worker.add_event(text)
        self.evolution.add_event(time.time(), text)
        self.edit_event.clear()

    def save_curves(self):
        curves = [r for r, _ in self.spectrum.curves]
        if not curves:
            QMessageBox.information(self, self.tr("warning"), self.tr("no_curves"))
            return
        start_dir = self.edit_folder.text().strip() or os.path.expanduser("~")
        default = os.path.join(start_dir, f"ZVA40_{datetime.now():%Y%m%d_%H%M%S}.csv")
        path, _ = QFileDialog.getSaveFileName(self, self.tr("save_curves"), default, "CSV (*.csv)")
        if not path:
            return
        meta = {"app": APP_NAME, "app_version": __version__,
                "instrument": self.worker.state.to_dict() if self.worker.state else {},
                "saved_at": datetime.now().isoformat(timespec="seconds"),
                "notes": self.edit_notes.text().strip()}
        try:
            paths = save_curves(path, curves, meta)
        except OSError as e:
            self.on_error(str(e))
            return
        self.append_log("info", "Curvas salvas: " + ", ".join(paths))
        QMessageBox.information(self, APP_NAME, self.tr("saved", paths="\n".join(paths)))

    def browse_folder(self):
        d = QFileDialog.getExistingDirectory(self, self.tr("folder"),
                                             self.edit_folder.text() or os.path.expanduser("~"))
        if d:
            self.edit_folder.setText(os.path.normpath(d))

    def open_session_folder(self):
        if self.session_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.session_folder))

    def show_viewer(self, folder: str | None = None):
        """Abre (ou traz para frente) o visualizador de sessões.

        Sem pasta: abre a sessão em andamento/última desta execução ou a mais recente
        da pasta de dados.
        """
        from ..storage.reader import list_sessions
        from .session_viewer import SessionViewer

        v = self.viewer
        if v is None:
            v = self.viewer = SessionViewer(self.tr, self.settings,
                                            base_dir=lambda: self.edit_folder.text().strip())
            v.destroyed.connect(lambda *_: setattr(self, "viewer", None))
        v.show()
        v.raise_()
        v.activateWindow()
        if not folder and v.s is None:
            recent = list_sessions(self.edit_folder.text().strip())
            folder = self.session_folder or (recent[0] if recent else None)
        if folder:
            if v.s is not None and os.path.normpath(v.s.folder) == os.path.normpath(folder):
                v.reload()
            else:
                v.open_session(folder)
        else:
            v.refresh_sessions()
        return v

    def show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle(self.tr("about"))
        box.setTextFormat(Qt.RichText)
        box.setText(self.tr("about_text", version=__version__))
        pix = QPixmap(resource_path("assets/R_S_logo.png"))
        if not pix.isNull():
            box.setIconPixmap(pix.scaledToHeight(48, Qt.SmoothTransformation))
        box.exec()

    def set_language(self, lang: str):
        self.tr.set_language(lang)
        self.settings.setValue("lang", lang)
        self.update_state()

    # ================================================================ temperatura (porta serial)
    def toggle_temp_monitor(self):
        if self.temp_monitor.running:
            self.temp_monitor.stop()
            self.lbl_temp_live.setText("")
            self.update_state()
        else:
            self.start_temp_monitor()

    def start_temp_monitor(self):
        if not self.temp_port():
            self.combo_port.setCurrentText(str(self.settings.value("temp_port", "")))
        port = self.temp_port()
        if not port or self.temp_monitor.running:
            return
        self.settings.setValue("temp_port", port)
        self.settings.setValue("baud", self.combo_baud.currentData())
        self.temp_monitor.start(port, int(self.combo_baud.currentData()))
        self.lbl_temp_live.setText(self.tr("temp_live_none"))
        self.append_log("info", f"Lendo a temperatura na porta {port}.")
        self.update_state()

    def on_temp_reading(self, r: Reading):
        self.evolution.add_temperature(r.wall.timestamp(), r.temperature_c, r.setpoint_c)
        self._show_temp_live()

    def _show_temp_live(self):
        last = self.temp_monitor.latest()
        if not self.temp_monitor.running:
            return
        if last is None:
            self.lbl_temp_live.setText(self.tr("temp_live_none"))
            return
        if last.status == "sensor_error":
            self.lbl_temp_live.setText(last.raw)
            return
        f = lambda v, spec: "—" if v is None else spec.format(v)
        self.lbl_temp_live.setText(self.tr(
            "temp_live", t=f(last.temperature_c, "{:.2f} °C"), sp=f(last.setpoint_c, "{:.1f} °C"),
            pwm=f(last.pwm, "{:.0f}"), age=f"{time.monotonic() - last.mono:.0f}"))

    def on_temp_state(self, state: str, message: str):
        prev, self.temp_state = self.temp_state, state
        if message and state != prev:
            self.append_log({"lost": "warn", "no_data": "warn", "sensor_error": "error"}.get(state, "info"),
                            message)
        self.update_state()

    def _update_temp_badge(self):
        tr = self.tr
        if self.combo_temp.currentData() != "serial" or not self.temp_monitor.running:
            self.badge_temp.hide()
            return
        self.badge_temp.show()
        t = self.temp_monitor.current()
        st = self.temp_monitor.state
        if st == "sensor_error":
            self._set_badge(self.badge_temp, tr("st_temp_err"), "bad")
        elif st == "lost":
            self._set_badge(self.badge_temp, tr("st_temp_lost"), "bad")
        elif t is not None:
            self._set_badge(self.badge_temp, tr("st_temp_ok", t=f"{t:.2f} °C"), "ok")
        elif st == "no_data" or self.temp_monitor.latest() is not None:
            self._set_badge(self.badge_temp, tr("st_temp_nodata"), "warn")
        else:
            self._set_badge(self.badge_temp, tr("st_temp_wait"), "muted")
        self.badge_temp.setToolTip(self.temp_monitor.port)
        if self.lbl_temp_live.isVisible():
            self._show_temp_live()

    def _push_manual_temp(self, *_):
        if self.combo_temp.currentData() == "manual":
            self.worker.manual_temperature.set(self.spin_temp.value())
        else:
            self.worker.manual_temperature.set(None)

    # ================================================================ slots do worker
    def on_resources(self, found: list):
        current = self.combo_addr.currentText() or str(self.settings.value("address", ""))
        self.combo_addr.clear()
        gpib = [r for r in found if r.upper().startswith("GPIB")]
        for r in gpib + [r for r in found if r not in gpib and not r.upper().startswith("ASRL")]:
            self.combo_addr.addItem(r)
        self.combo_addr.addItem(SIM_ADDRESS)
        self.combo_addr.setItemData(self.combo_addr.count() - 1, self.tr("simulator"), Qt.ToolTipRole)
        if current:
            self.combo_addr.setCurrentText(current)
        elif gpib:
            self.combo_addr.setCurrentText(gpib[0])
        else:
            self.combo_addr.setCurrentText("GPIB0::20::INSTR")
        self.refresh_serial_ports()

    def temp_port(self) -> str:
        return port_from_label(self.combo_port.currentText())

    def refresh_serial_ports(self):
        """Preenche a lista de portas com o nome de cada dispositivo e escolhe o Arduino."""
        ports = serial_ports()
        cur = self.temp_port() or str(self.settings.value("temp_port", ""))
        if self.temp_monitor.running:
            cur = self.temp_monitor.port
        devices = [p.device for p in ports]
        if cur not in devices and cur != SIM_PORT:
            arduinos = [p.device for p in ports if p.arduino_like]
            if len(arduinos) == 1 or (not cur and arduinos):
                cur = arduinos[0]           # porta salva sumiu (ou nunca escolhida): usa o Arduino
        self.combo_port.clear()
        for p in ports:
            self.combo_port.addItem(p.label, p.device)
        self.combo_port.addItem(SIM_PORT, SIM_PORT)
        self.combo_port.setItemData(self.combo_port.count() - 1, self.tr("simulator"), Qt.ToolTipRole)
        idx = self.combo_port.findData(cur)
        if idx >= 0:
            self.combo_port.setCurrentIndex(idx)
        elif cur:
            self.combo_port.setCurrentText(cur)

    def on_connected(self, state):
        self.is_connected = True
        self.lbl_idn.setText(state.idn)
        self.update_state()

    def on_disconnected(self):
        self.is_connected = False
        self.cal = None
        self.lbl_idn.setText("")
        self.update_state()

    def on_config(self, cfg: SweepConfig, origin: str):
        widgets = (self.spin_start, self.spin_stop, self.spin_points, self.spin_power, self.combo_ifbw)
        for wdg in widgets:
            wdg.blockSignals(True)
        self.spin_start.setValue(cfg.start_hz / 1e9)
        self.spin_stop.setValue(cfg.stop_hz / 1e9)
        self.spin_points.setValue(int(cfg.points))
        self.spin_power.setValue(cfg.power_dbm)
        idx = self.combo_ifbw.findData(cfg.ifbw_hz)
        if idx < 0:
            self.combo_ifbw.addItem(fmt_hz(cfg.ifbw_hz), cfg.ifbw_hz)
            idx = self.combo_ifbw.count() - 1
        self.combo_ifbw.setCurrentIndex(idx)
        for wdg in widgets:
            wdg.blockSignals(False)
        if origin == "cal":
            self.chk_use_vna.setChecked(False)
            self.append_log("info", "Campos preenchidos com a faixa da calibração. "
                                    "Eles serão aplicados ao VNA na próxima medição.")
        self.update_state()

    def on_cal(self, cal: CalInfo):
        self.cal = cal
        self.update_status_line()

    def on_comm(self, state: str):
        self.comm = state
        self.update_status_line()

    def on_busy(self, busy: bool):
        self.is_busy = busy
        self.update_state()

    def on_single(self, r):
        self.spectrum.add_curve(r, self.chk_hold.isChecked())
        self.tabs.setCurrentWidget(self.spectrum)
        m = re.search(r"(\d+)$", self.edit_label.text())
        if m:  # Traco_01 -> Traco_02
            n = m.group(1)
            self.edit_label.setText(self.edit_label.text()[: m.start()] + str(int(n) + 1).zfill(len(n)))

    def on_sweep(self, r):
        self.n_sweeps += 1
        self.mode = r.mode
        self.spectrum.set_live(r)
        self.evolution.add(r)
        self.mapview.add(r)

    def on_next(self, due: float, mode: str):
        self.next_due = due
        self.mode = mode

    def on_cont_started(self, folder: str):
        self.session_folder = folder
        self.update_state()

    def on_cont_finished(self, folder: str, n: int):
        self.is_continuous = False
        self.is_stopping = False
        self.next_due = None
        self.comm = "ok"
        self.update_state()
        if self.closing:
            self.close()
            return
        if folder:
            QMessageBox.information(self, APP_NAME, self.tr("session_done", n=n, folder=folder))

    def on_error(self, msg: str):
        self.append_log("error", msg)
        if not self.closing:
            QMessageBox.critical(self, self.tr("error"), msg)

    def append_log(self, level: str, msg: str):
        color = {"error": theme.RED, "warn": theme.AMBER, "warning": theme.AMBER}.get(level, theme.MUTED)
        stamp = datetime.now().strftime("%H:%M:%S")
        safe = msg.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>")
        self.log_view.appendHtml(f'<span style="color:{theme.MUTED}">{stamp}</span> '
                                 f'<span style="color:{color}">{safe}</span>')
        if level == "error":
            self.tabs.setTabText(3, self.tr("tab_log") + " ●")

    # ================================================================ persistência
    _FIELDS = {
        "start_ghz": ("spin_start", 1.0), "stop_ghz": ("spin_stop", 4.0),
        "points": ("spin_points", 1001), "power": ("spin_power", 0.0),
        "interval": ("spin_interval", 30.0), "fast": ("spin_fast", 5.0),
        "df_mhz": ("spin_df", 2.0), "ddb": ("spin_ddb", 1.0), "calm": ("spin_calm", 6),
        "temp_manual": ("spin_temp", 20.0),
    }
    _CHECKS = {"use_vna": ("chk_use_vna", True), "binary": ("chk_binary", False),
               "s11": ("chk_s11", True), "s21": ("chk_s21", True),
               "adaptive": ("chk_adaptive", True), "hold": ("chk_hold", False)}
    _TEXTS = {"folder": ("edit_folder", ""), "session": ("edit_session", "sensor_gelo"),
              "notes": ("edit_notes", ""), "label": ("edit_label", "Curva_01")}

    def _load_settings(self):
        st = self.settings
        for key, (attr, default) in self._FIELDS.items():
            w = getattr(self, attr)
            v = st.value(key, default)
            try:
                w.setValue(type(default)(float(v)) if isinstance(default, int) else float(v))
            except (TypeError, ValueError):
                w.setValue(default)
        for key, (attr, default) in self._CHECKS.items():
            getattr(self, attr).setChecked(str(st.value(key, default)).lower() in ("true", "1"))
        for key, (attr, default) in self._TEXTS.items():
            getattr(self, attr).setText(str(st.value(key, default)))
        if not self.edit_folder.text():
            self.edit_folder.setText(os.path.join(os.path.expanduser("~"), "Documents", "ZVA40_dados"))
        for combo, key, default in ((self.combo_ifbw, "ifbw", 10e3), (self.combo_temp, "temp_src", "none"),
                                    (self.combo_kind["S11"], "kind_S11", "max"),
                                    (self.combo_kind["S21"], "kind_S21", "min"),
                                    (self.combo_baud, "baud", 9600)):
            v = st.value(key, default)
            for i in range(combo.count()):
                if str(combo.itemData(i)) == str(v) or (
                        isinstance(default, float) and float(combo.itemData(i)) == float(v)):
                    combo.setCurrentIndex(i)
                    break
        self.combo_track.setCurrentText(str(st.value("track", "S21")))
        self.combo_addr.setCurrentText(str(st.value("address", "GPIB0::20::INSTR")))
        geo = st.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)

    def _save_settings(self):
        st = self.settings
        for key, (attr, _) in self._FIELDS.items():
            st.setValue(key, getattr(self, attr).value())
        for key, (attr, _) in self._CHECKS.items():
            st.setValue(key, getattr(self, attr).isChecked())
        for key, (attr, _) in self._TEXTS.items():
            st.setValue(key, getattr(self, attr).text())
        st.setValue("ifbw", self.combo_ifbw.currentData())
        st.setValue("temp_src", self.combo_temp.currentData())
        for p, c in self.combo_kind.items():
            st.setValue(f"kind_{p}", c.currentData())
        st.setValue("baud", self.combo_baud.currentData())
        st.setValue("track", self.combo_track.currentText())
        st.setValue("temp_port", self.temp_port())
        st.setValue("address", self.combo_addr.currentText())
        st.setValue("geometry", self.saveGeometry())

    # ================================================================ fechar
    def closeEvent(self, event):
        if self.is_continuous:
            if not self.closing:
                ans = QMessageBox.question(self, APP_NAME, self.tr("confirm_exit"),
                                           QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ans != QMessageBox.Yes:
                    event.ignore()
                    return
                self.closing = True
                self.is_stopping = True
                self.worker.request_stop()
                self.update_state()
            event.ignore()  # fecha quando a sessão terminar de gravar
            return
        self._save_settings()
        if self.viewer is not None:
            self.viewer.close()
        self.temp_monitor.stop()
        if self.is_connected:
            QMetaObject.invokeMethod(self.worker, "disconnect_instrument", Qt.BlockingQueuedConnection)
        self.thread_.quit()
        self.thread_.wait(15000)
        event.accept()
