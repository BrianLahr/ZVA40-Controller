"""Visualizador de sessões gravadas: resumo, linha do tempo, mapa de calor e
animação das curvas S11/S21 (com destaque para os trechos em modo rápido).

Abre numa janela própria, então dá para rever uma sessão (inclusive a que está
sendo gravada) sem atrapalhar a medição.
"""

from __future__ import annotations

import html
import os
from bisect import bisect_right
from datetime import datetime

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QProgressDialog, QPushButton, QSlider, QSpinBox, QSplitter, QTabWidget, QTextBrowser,
    QVBoxLayout, QWidget,
)

from ..storage.reader import Session, SessionError, list_sessions, load_session
from . import theme
from .plots import AXIS_FONT, _style_plot

SPEEDS = (1, 2, 5, 10, 20, 30)
GIF_MAX_FRAMES = 400
FAST_BRUSH = (245, 165, 36, 30)


class _Cancelled(Exception):
    pass


def _icon(name: str, color: str = theme.TEXT):
    try:
        import qtawesome as qta

        return qta.icon(name, color=color)
    except Exception:
        from PySide6.QtGui import QIcon

        return QIcon()


def _hms(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S") if np.isfinite(ts) else "—"


def _dur(s: float) -> str:
    if not np.isfinite(s):
        return "—"
    s = int(round(max(0.0, s)))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def _hz(v) -> str:
    if v is None:
        return "—"
    v = float(v)
    for unit, k in (("GHz", 1e9), ("MHz", 1e6), ("kHz", 1e3)):
        if abs(v) >= k:
            return f"{v / k:g} {unit}"
    return f"{v:g} Hz"


def _qimage_to_pil(img: QImage):
    from PIL import Image

    img = img.convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    return Image.frombuffer("RGB", (w, h), bytes(img.constBits()), "raw", "RGB", bpl, 1).copy()


class SessionViewer(QWidget):
    def __init__(self, tr, settings: QSettings | None = None, base_dir=None, parent=None):
        super().__init__(parent, Qt.Window)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setObjectName("central")
        self.tr = tr
        self.settings = settings or QSettings("ZVA40Controller", "ZVA40Controller")
        # pasta de dados (str ou função que devolve a pasta atual da janela principal)
        self._base_dir = base_dir
        self.s: Session | None = None
        self.i = 0
        self.part_shown: int | None = None
        self.segment: tuple[int, int] | None = None
        self._order: list[int] = []
        self._syncing = False
        self._range_cache: dict = {}
        self.zoom_mode = "full"  # "full" (faixa inteira) ou "res" (zoom na ressonância)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.setAcceptDrops(True)
        self.resize(1400, 880)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # ------------------------------------------------------------ topo
        top = QHBoxLayout()
        self.lbl_session = QLabel()
        self.combo_sessions = QComboBox()
        self.combo_sessions.setMinimumWidth(360)
        self.combo_sessions.activated.connect(self._pick_from_combo)
        self.btn_browse = QPushButton(icon=_icon("mdi6.folder-search-outline"))
        self.btn_browse.clicked.connect(self.browse)
        self.btn_reload = QPushButton(icon=_icon("mdi6.refresh"))
        self.btn_reload.clicked.connect(self.reload)
        self.btn_explorer = QPushButton(icon=_icon("mdi6.folder-open-outline"))
        self.btn_explorer.setProperty("kind", "flat")
        self.btn_explorer.clicked.connect(self.open_in_explorer)
        top.addWidget(self.lbl_session)
        top.addWidget(self.combo_sessions, 1)
        top.addWidget(self.btn_browse)
        top.addWidget(self.btn_reload)
        top.addWidget(self.btn_explorer)
        root.addLayout(top)
        self.lbl_hint = QLabel(wordWrap=True)
        self.lbl_hint.setProperty("role", "hint")
        root.addWidget(self.lbl_hint)

        # ------------------------------------------------------------ corpo
        body = QSplitter(Qt.Horizontal)
        root.addWidget(body, 1)

        left = QSplitter(Qt.Vertical)
        self.summary = QTextBrowser()
        self.summary.setOpenExternalLinks(False)
        self.summary.anchorClicked.connect(lambda u: QDesktopServices.openUrl(u))
        self.list_fast = QListWidget()
        self.list_fast.itemClicked.connect(self._pick_segment)
        self.list_fast.itemDoubleClicked.connect(lambda it: (self._pick_segment(it), self.play()))
        self.list_events = QListWidget()
        self.list_events.itemClicked.connect(lambda it: self.set_index(it.data(Qt.UserRole)))
        self.lbl_summary, self.lbl_fast, self.lbl_events = QLabel(), QLabel(), QLabel()
        for lbl, w in ((self.lbl_summary, self.summary), (self.lbl_fast, self.list_fast),
                       (self.lbl_events, self.list_events)):
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(2)
            lbl.setProperty("role", "hint")
            v.addWidget(lbl)
            v.addWidget(w)
            left.addWidget(box)
        left.setSizes([440, 200, 160])
        body.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.right_split = QSplitter(Qt.Vertical)
        rv.addWidget(self.right_split, 1)
        body.addWidget(right)
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setSizes([340, 1060])

        # curvas
        self.curve_panel = QWidget()
        cv = QVBoxLayout(self.curve_panel)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(2)
        cbar = QHBoxLayout()
        self.lbl_show = QLabel()
        self.combo_y = QComboBox()
        self.combo_y.addItems(["dB", "°"])
        self.combo_y.currentIndexChanged.connect(self._y_changed)
        self.param_box = QHBoxLayout()
        self.chk_params: dict[str, QCheckBox] = {}
        self.lbl_trail = QLabel()
        self.spin_trail = QSpinBox()
        self.spin_trail.setRange(0, 20)
        self.spin_trail.setValue(5)
        self.spin_trail.valueChanged.connect(self._rebuild_curve_items)
        self.chk_fixed = QCheckBox()
        self.chk_fixed.setChecked(True)
        self.chk_fixed.toggled.connect(lambda _: self._reapply_zoom())
        self.btn_zoom = QPushButton()
        self.btn_zoom.setProperty("kind", "flat")
        self.btn_zoom.clicked.connect(self.reset_zoom)
        self.btn_zoom_res = QPushButton(icon=_icon("mdi6.magnify-scan"))
        self.btn_zoom_res.setProperty("kind", "flat")
        self.btn_zoom_res.clicked.connect(self.zoom_resonance)
        for w in (self.lbl_show, self.combo_y):
            cbar.addWidget(w)
        cbar.addSpacing(10)
        cbar.addLayout(self.param_box)
        cbar.addSpacing(10)
        cbar.addWidget(self.lbl_trail)
        cbar.addWidget(self.spin_trail)
        cbar.addWidget(self.chk_fixed)
        cbar.addStretch()
        cbar.addWidget(self.btn_zoom_res)
        cbar.addWidget(self.btn_zoom)
        cv.addLayout(cbar)
        self.pw = pg.PlotWidget()
        _style_plot(self.pw)
        self.legend = self.pw.addLegend(offset=(-10, 10), labelTextColor=theme.TEXT)
        cv.addWidget(self.pw, 1)
        self.right_split.addWidget(self.curve_panel)
        self.main_items: dict[str, pg.PlotDataItem] = {}
        self.mark_items: dict[str, pg.PlotDataItem] = {}
        self.trail_items: dict[str, list[pg.PlotDataItem]] = {}

        # abas de baixo: linha do tempo / mapa / log
        self.tabs = QTabWidget()
        self.glw = pg.GraphicsLayoutWidget()
        self.p_freq = self.glw.addPlot(row=0, col=0, axisItems={"bottom": pg.DateAxisItem()})
        self.p_level = self.glw.addPlot(row=1, col=0, axisItems={"bottom": pg.DateAxisItem()})
        self.p_temp = self.glw.addPlot(row=2, col=0, axisItems={"bottom": pg.DateAxisItem()})
        self.tplots = (self.p_freq, self.p_level, self.p_temp)
        for p in self.tplots:
            p.showGrid(x=True, y=True, alpha=0.15)
            for name in ("left", "bottom"):
                ax = p.getAxis(name)
                ax.setTickFont(AXIS_FONT)
                ax.setPen(pg.mkPen(theme.BORDER))
                ax.setTextPen(pg.mkPen(theme.MUTED))
            p.getAxis("left").setWidth(70)
        self.p_level.setXLink(self.p_freq)
        self.p_temp.setXLink(self.p_freq)
        for p in (self.p_freq, self.p_level):  # horário só embaixo: sobra altura p/ os gráficos
            p.getAxis("bottom").setStyle(showValues=False)
            p.getAxis("bottom").setHeight(6)
        self.glw.ci.layout.setVerticalSpacing(2)
        self.glw.scene().sigMouseClicked.connect(self._timeline_clicked)

        heat = QWidget()
        hv = QVBoxLayout(heat)
        hv.setContentsMargins(4, 4, 4, 4)
        hbar = QHBoxLayout()
        self.lbl_heat = QLabel()
        self.combo_heat = QComboBox()
        self.combo_heat.currentIndexChanged.connect(lambda _: self._draw_heatmap(force=True))
        hbar.addWidget(self.lbl_heat)
        hbar.addWidget(self.combo_heat)
        hbar.addStretch()
        hv.addLayout(hbar)
        self.hw = pg.PlotWidget()
        _style_plot(self.hw)
        self.himg = pg.ImageItem(axisOrder="row-major")
        self.hw.addItem(self.himg)
        self.hbar_color = pg.ColorBarItem(colorMap=pg.colormap.get("viridis"), interactive=False,
                                          width=12)
        self.hbar_color.setImageItem(self.himg, insert_in=self.hw.getPlotItem())
        self.hline = pg.InfiniteLine(angle=0, pen=pg.mkPen("#ffffff", width=1))
        self.hw.addItem(self.hline)
        self.hw.scene().sigMouseClicked.connect(self._heat_clicked)
        self.heat_regions: list = []
        hv.addWidget(self.hw, 1)

        self.log_view = QPlainTextEdit(readOnly=True)
        for w in (self.glw, heat, self.log_view):
            self.tabs.addTab(w, "")
        self.right_split.addWidget(self.tabs)
        self.right_split.setSizes([470, 400])

        # ------------------------------------------------------------ transporte
        tb = QHBoxLayout()
        self.btn_first = self._tbtn("mdi6.skip-previous", self.first)
        self.btn_prev = self._tbtn("mdi6.step-backward", lambda: self.step(-1))
        self.btn_play = self._tbtn("mdi6.play", self.toggle_play)
        self.btn_play.setFixedWidth(46)
        self.btn_next = self._tbtn("mdi6.step-forward", lambda: self.step(1))
        self.btn_last = self._tbtn("mdi6.skip-next", self.last)
        for b in (self.btn_first, self.btn_prev, self.btn_play, self.btn_next, self.btn_last):
            tb.addWidget(b)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.valueChanged.connect(lambda v: None if self._syncing else self.set_index(v))
        tb.addWidget(self.slider, 1)
        self.lbl_pos = QLabel()
        self.lbl_pos.setMinimumWidth(130)
        tb.addWidget(self.lbl_pos)
        self.combo_scope = QComboBox()
        self.combo_scope.addItems(["", "", ""])
        self.combo_scope.currentIndexChanged.connect(self._scope_changed)
        self.combo_speed = QComboBox()
        for v in SPEEDS:
            self.combo_speed.addItem("", v)
        self.combo_speed.setCurrentIndex(SPEEDS.index(5))
        self.combo_speed.currentIndexChanged.connect(self._speed_changed)
        self.chk_loop = QCheckBox()
        self.chk_loop.setChecked(True)
        tb.addWidget(self.combo_scope)
        tb.addWidget(self.combo_speed)
        tb.addWidget(self.chk_loop)
        tb.addSpacing(12)
        self.btn_gif = QPushButton(icon=_icon("mdi6.file-gif-box"))
        self.btn_gif.clicked.connect(self.export_gif)
        self.btn_png = QPushButton(icon=_icon("mdi6.image-outline"))
        self.btn_png.clicked.connect(self.save_png)
        self.btn_csv = QPushButton(icon=_icon("mdi6.file-delimited-outline"))
        self.btn_csv.clicked.connect(self.save_csv)
        for b in (self.btn_gif, self.btn_png, self.btn_csv):
            tb.addWidget(b)
        root.addLayout(tb)

        for key, fn in ((Qt.Key_Space, self.toggle_play), (Qt.Key_Right, lambda: self.step(1)),
                        (Qt.Key_Left, lambda: self.step(-1)), (Qt.Key_Home, self.first),
                        (Qt.Key_End, self.last)):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(fn)

        tr.bind(self.retranslate)
        geo = self.settings.value("viewer/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self.refresh_sessions()
        self._update_enabled()

    # ================================================================== básicos
    def _tbtn(self, icon_name: str, fn) -> QPushButton:
        b = QPushButton(icon=_icon(icon_name))
        b.clicked.connect(fn)
        b.setFixedWidth(38)
        return b

    def base_dir(self) -> str:
        d = self._base_dir() if callable(self._base_dir) else self._base_dir
        return d or str(self.settings.value("folder", "")) or os.path.join(
            os.path.expanduser("~"), "Documents", "ZVA40_dados")

    def retranslate(self):
        t = self.tr
        self.setWindowTitle(t("sv_title") + (f" — {self.s.name}" if self.s else ""))
        self.lbl_session.setText(t("sv_session"))
        self.btn_browse.setText(t("sv_browse"))
        self.btn_reload.setText(t("sv_reload"))
        self.btn_reload.setToolTip(t("sv_reload_tip"))
        self.btn_explorer.setToolTip(t("open_folder"))
        self.lbl_summary.setText(t("sv_summary").upper())
        self.lbl_fast.setText(t("sv_fast_segments").upper() + " · " + t("sv_fast_hint"))
        self.lbl_events.setText(t("sv_events").upper())
        self.lbl_show.setText(t("show"))
        self.combo_y.setItemText(0, t("y_db"))
        self.combo_y.setItemText(1, t("y_phase"))
        self.lbl_trail.setText(t("sv_trail"))
        self.spin_trail.setToolTip(t("sv_trail_tip"))
        self.chk_fixed.setText(t("sv_fixed"))
        self.chk_fixed.setToolTip(t("sv_fixed_tip"))
        self.btn_zoom.setText(t("sv_full_view"))
        self.btn_zoom_res.setText(t("sv_zoom_res"))
        self.btn_zoom_res.setToolTip(t("sv_zoom_res_tip"))
        for i, k in enumerate(("sv_timeline", "sv_heatmap", "sv_log")):
            self.tabs.setTabText(i, t(k))
        self.lbl_heat.setText(t("sv_heat_param"))
        for i, k in enumerate(("sv_scope_all", "sv_scope_fast", "sv_scope_seg")):
            self.combo_scope.setItemText(i, t(k))
        for i, v in enumerate(SPEEDS):
            self.combo_speed.setItemText(i, t("sv_speed", n=v))
        self.chk_loop.setText(t("sv_loop"))
        self.btn_gif.setText(t("sv_gif"))
        self.btn_png.setText(t("sv_png"))
        self.btn_csv.setText(t("sv_csv"))
        self.btn_play.setToolTip(t("sv_play_tip"))
        self.btn_first.setToolTip(t("sv_first"))
        self.btn_last.setToolTip(t("sv_last"))
        self.btn_prev.setToolTip(t("sv_prev"))
        self.btn_next.setToolTip(t("sv_next"))
        for p, key in ((self.p_freq, "sv_ax_freq"), (self.p_level, "sv_ax_level"),
                       (self.p_temp, "sv_ax_temp")):
            p.setLabel("left", t(key), **{"color": theme.MUTED, "font-size": "9pt"})
        self.p_temp.setLabel("bottom", t("time_axis"), **{"color": theme.MUTED, "font-size": "9pt"})
        self.pw.setLabel("bottom", t("freq_axis"), **{"color": theme.MUTED, "font-size": "9pt"})
        self.pw.setLabel("left", t("y_phase") if self._phase() else t("y_db"),
                         **{"color": theme.MUTED, "font-size": "9pt"})
        self.hw.setLabel("bottom", t("freq_axis"), **{"color": theme.MUTED, "font-size": "9pt"})
        self.hw.setLabel("left", t("map_y"), **{"color": theme.MUTED, "font-size": "9pt"})
        if self.s is None:
            self.lbl_hint.setText(t("sv_drop_hint"))
        else:
            self._fill_summary()
            self._fill_lists()
            self.set_index(self.i)

    def _phase(self) -> bool:
        return self.combo_y.currentIndex() == 1

    def _update_enabled(self):
        has = self.s is not None and self.s.n > 0
        for w in (self.btn_first, self.btn_prev, self.btn_play, self.btn_next, self.btn_last,
                  self.slider, self.combo_scope, self.combo_speed, self.chk_loop, self.btn_gif,
                  self.btn_png, self.btn_csv, self.btn_reload, self.btn_explorer):
            w.setEnabled(has)
        self.lbl_hint.setVisible(not has)

    # ================================================================== sessões
    def refresh_sessions(self, select: str | None = None):
        cur = select or (self.s.folder if self.s else None)
        self.combo_sessions.blockSignals(True)
        self.combo_sessions.clear()
        folders = list_sessions(self.base_dir())
        if cur and os.path.normpath(cur) not in [os.path.normpath(f) for f in folders]:
            folders.insert(0, cur)
        for f in folders:
            self.combo_sessions.addItem(os.path.basename(os.path.normpath(f)), f)
            self.combo_sessions.setItemData(self.combo_sessions.count() - 1, f, Qt.ToolTipRole)
        if not folders:
            self.combo_sessions.addItem(self.tr("sv_none", folder=self.base_dir()), None)
        elif cur:
            idx = [os.path.normpath(f) for f in folders].index(os.path.normpath(cur))
            self.combo_sessions.setCurrentIndex(idx)
        else:
            self.combo_sessions.setCurrentIndex(-1)
            self.combo_sessions.setPlaceholderText(self.tr("sv_pick"))
        self.combo_sessions.blockSignals(False)

    def _pick_from_combo(self, idx: int):
        folder = self.combo_sessions.itemData(idx)
        if folder:
            self.open_session(folder)

    def browse(self):
        start = str(self.settings.value("viewer/last_dir", "")) or self.base_dir()
        d = QFileDialog.getExistingDirectory(self, self.tr("sv_browse"), start)
        if d:
            self.settings.setValue("viewer/last_dir", os.path.dirname(os.path.normpath(d)))
            self.open_session(d)

    def reload(self):
        if self.s is not None:
            at_end = self.i >= self.s.n - 1
            self.open_session(self.s.folder, keep_index=None if at_end else self.i, go_last=at_end)

    def open_in_explorer(self):
        if self.s is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.s.folder))

    def open_session(self, folder: str, keep_index: int | None = None, go_last: bool = False) -> bool:
        self.pause()
        dlg = QProgressDialog(self.tr("sv_loading", name=os.path.basename(os.path.normpath(folder))),
                              self.tr("sv_cancel"), 0, 1000, self)
        dlg.setWindowTitle(self.tr("sv_title"))
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(300)

        def progress(frac: float, _name: str):
            dlg.setValue(int(frac * 1000))
            QApplication.processEvents()
            if dlg.wasCanceled():
                raise _Cancelled()

        try:
            s = load_session(folder, progress)
        except _Cancelled:
            return False
        except (SessionError, OSError, ValueError) as e:
            dlg.close()
            QMessageBox.warning(self, self.tr("sv_title"), self.tr("sv_load_error", err=str(e)))
            return False
        finally:
            dlg.close()
        self.s = s
        self.segment = None
        self.part_shown = None
        self._range_cache = {}
        self.refresh_sessions(select=s.folder)
        self._build_param_controls()
        self._rebuild_curve_items()
        self._draw_timeline()
        self.combo_heat.blockSignals(True)
        self.combo_heat.clear()
        self.combo_heat.addItems(s.params)
        track = (s.metadata.get("settings") or {}).get("track_param")
        if track in s.params:
            self.combo_heat.setCurrentText(track)
        self.combo_heat.blockSignals(False)
        self.log_view.setPlainText(s.log_text)
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, s.n - 1))
        self.slider.blockSignals(False)
        if self.combo_scope.currentIndex() == 2:
            self.combo_scope.setCurrentIndex(1 if s.fast_segments() else 0)
        self._update_enabled()
        self.retranslate()
        if s.n:
            if go_last:
                idx = s.n - 1
            elif keep_index is not None:
                idx = min(keep_index, s.n - 1)
            else:
                segs = s.fast_segments()
                idx = segs[0][0] if segs else 0
            self.set_index(idx)
            self.reset_zoom()
            self._draw_heatmap(force=True)
        return True

    # ================================================================== painéis
    def _fill_summary(self):
        s, t = self.s, self.tr
        md = s.metadata
        st = md.get("settings") or {}
        sw = md.get("sweep_used") or st.get("sweep") or {}
        ad = st.get("adaptive") or {}
        cal = md.get("calibration_at_start") or {}
        inst = md.get("instrument") or {}
        tcfg = st.get("temperature") or {}
        fast_n = sum(1 for m in s.mode if m == "fast")
        rows: list[tuple[str, str]] = []

        def add(key, value):
            rows.append((t(key), value))

        add("sv_s_session", html.escape(st.get("session_name") or s.name))
        if st.get("notes"):
            add("sv_s_notes", html.escape(st["notes"]))
        start = s.t[0] if s.n else np.nan
        end = s.t[-1] if s.n else np.nan
        add("sv_s_start", datetime.fromtimestamp(start).strftime("%d/%m/%Y %H:%M:%S")
            if np.isfinite(start) else html.escape(str(md.get("started_at", "—"))))
        end_txt = _hms(end)
        if not s.finished:
            end_txt += f" <span style='color:{theme.AMBER}'>{t('sv_s_running')}</span>"
        add("sv_s_end", end_txt)
        add("sv_s_duration", _dur(end - start) if s.n else "—")
        add("sv_s_sweeps", t("sv_s_sweeps_v", n=s.n, normal=s.n - fast_n, fast=fast_n))
        segs = s.fast_segments()
        add("sv_fast_segments", str(len(segs)))
        if ad:
            add("sv_s_intervals", t("sv_s_intervals_v", normal=f"{ad.get('normal_interval_s', 0):g}",
                                   fast=f"{ad.get('fast_interval_s', 0):g}")
                if ad.get("enabled", True) else f"{ad.get('normal_interval_s', 0):g} s")
            if ad.get("enabled", True):
                add("sv_s_triggers", f"Δf {_hz(ad.get('delta_freq_hz'))} · "
                                     f"Δ {ad.get('delta_level_db', 0):g} dB · "
                                     + t("sv_s_calm", n=ad.get("calm_sweeps", "—")))
        if s.n:
            dt = np.diff(s.t)
            if dt.size:
                add("sv_s_real_interval", t("sv_s_real_interval_v", med=f"{np.median(dt):.1f}",
                                           mn=f"{dt.min():.1f}", mx=f"{dt.max():.1f}"))
        if sw:
            add("sv_s_range", f"{_hz(sw.get('start_hz'))} – {_hz(sw.get('stop_hz'))}")
            add("sv_s_points", str(sw.get("points", "—")))
            add("sv_s_ifbw", _hz(sw.get("ifbw_hz")))
            if sw.get("power_dbm") is not None:
                add("sv_s_power", f"{sw['power_dbm']:g} dBm")
        if len(s.parts) > 1:
            add("sv_s_parts", str(len(s.parts)))
        add("sv_s_params", ", ".join(s.params))
        if cal:
            color = theme.GREEN if cal.get("status") == "ok" else theme.AMBER
            add("sv_s_cal", f"<span style='color:{color}'>{html.escape(str(cal.get('status')))}</span>"
                + (f"<br><span style='color:{theme.MUTED}'>{html.escape(cal.get('detail', ''))}</span>"
                   if cal.get("detail") else ""))
        if inst:
            add("sv_s_instrument", html.escape(f"{inst.get('idn', '')}") +
                f"<br><span style='color:{theme.MUTED}'>{html.escape(str(inst.get('address', '')))}</span>")
        if tcfg:
            src = {"serial": t("temp_serial"), "manual": t("temp_manual"),
                   "none": t("temp_none")}.get(tcfg.get("source"), tcfg.get("source", "—"))
            if tcfg.get("source") == "serial":
                src += f" ({html.escape(str(tcfg.get('serial_port', '')))})"
            add("sv_s_temp_source", src)
        temps = s.temperature_c[np.isfinite(s.temperature_c)]
        log = s.temperature_log
        if log is not None and np.isfinite(log.temperature_c).any():
            tt = log.temperature_c[np.isfinite(log.temperature_c)]
            add("sv_s_temp_range", t("sv_s_temp_range_v", lo=f"{tt.min():.2f}", hi=f"{tt.max():.2f}",
                                    first=f"{tt[0]:.2f}", last=f"{tt[-1]:.2f}"))
            err = log.sensor_errors
            txt = t("sv_s_temp_readings_v", n=log.t.size)
            if err:
                txt += f" · <span style='color:{theme.RED}'>{t('sv_s_temp_errors', n=err)}</span>"
            add("sv_s_temp_readings", txt)
        elif temps.size:
            add("sv_s_temp_range", t("sv_s_temp_range_v", lo=f"{temps.min():.2f}",
                                    hi=f"{temps.max():.2f}", first=f"{temps[0]:.2f}",
                                    last=f"{temps[-1]:.2f}"))
        for p in s.params:
            fr = s.features[p].freq_hz
            ok = fr[np.isfinite(fr)]
            if ok.size > 1:
                add("sv_s_shift", f"{p}: {_hz(ok[0])} → {_hz(ok[-1])} "
                                  f"(Δ {(ok[-1] - ok[0]) / 1e6:+.2f} MHz)")
        add("sv_events", str(len(s.events)))
        if s.truncated_rows:
            add("sv_s_cut", t("sv_s_cut_v", n=s.truncated_rows))
        add("sv_s_size", f"{s.size_bytes / 1e6:.1f} MB")
        if md.get("app_version"):
            add("sv_s_version", html.escape(str(md["app_version"])))
        add("sv_s_folder", f"<a style='color:{theme.ACCENT}' href='{QUrl.fromLocalFile(s.folder).toString()}'>"
                           f"{html.escape(s.folder)}</a>")
        body = "".join(
            f"<tr><td style='color:{theme.MUTED}; padding:2px 10px 2px 0; white-space:nowrap' valign='top'>"
            f"{k}</td><td style='padding:2px 0'>{v}</td></tr>" for k, v in rows)
        self.summary.setHtml(f"<table cellspacing='0'>{body}</table>")

    def _fill_lists(self):
        s, t = self.s, self.tr
        self.list_fast.clear()
        track = (s.metadata.get("settings") or {}).get("track_param") or (s.params[-1] if s.params else "")
        for k, (a, b) in enumerate(s.fast_segments(), 1):
            fr = s.features.get(track)
            df = ""
            if fr is not None:
                lo = fr.freq_hz[a - 1] if a > 0 else fr.freq_hz[a]
                if np.isfinite(lo) and np.isfinite(fr.freq_hz[b]):
                    df = f" · Δf {(fr.freq_hz[b] - lo) / 1e6:+.1f} MHz"
            it = QListWidgetItem(t("sv_seg_item", k=k, t0=_hms(s.t[a]), t1=_hms(s.t[b]),
                                   n=b - a + 1) + df)
            it.setData(Qt.UserRole, (a, b))
            self.list_fast.addItem(it)
        if self.list_fast.count() == 0:
            it = QListWidgetItem(t("sv_no_fast"))
            it.setFlags(Qt.NoItemFlags)
            self.list_fast.addItem(it)
        self.list_events.clear()
        for when, _el, text in s.events:
            it = QListWidgetItem(f"{_hms(when)}  {text}")
            it.setData(Qt.UserRole, s.nearest(when))
            self.list_events.addItem(it)
        if self.list_events.count() == 0:
            it = QListWidgetItem(t("sv_no_events"))
            it.setFlags(Qt.NoItemFlags)
            self.list_events.addItem(it)

    def _build_param_controls(self):
        while self.param_box.count():
            w = self.param_box.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.chk_params = {}
        for p in self.s.params:
            c = QCheckBox(p)
            c.setChecked(True)
            c.setStyleSheet(f"color: {theme.PARAM_COLORS.get(p, theme.ACCENT)}; font-weight: 600;")
            c.toggled.connect(lambda _=False: (self.set_index(self.i), self._reapply_zoom()))
            self.param_box.addWidget(c)
            self.chk_params[p] = c

    def _rebuild_curve_items(self):
        self.pw.clear()
        self.legend.clear()
        self.main_items, self.mark_items, self.trail_items = {}, {}, {}
        if self.s is None:
            return
        n_trail = self.spin_trail.value()
        for p in self.s.params:
            c = QColor(theme.PARAM_COLORS.get(p, theme.ACCENT))
            items = []
            for k in range(n_trail, 0, -1):  # mais antigas primeiro (ficam embaixo)
                cc = QColor(c)
                cc.setAlpha(int(25 + 130 * (1 - k / (n_trail + 1))))
                it = pg.PlotDataItem([], [], pen=pg.mkPen(cc, width=1))
                self.pw.addItem(it)
                items.append(it)
            self.trail_items[p] = items[::-1]  # [0] = sweep anterior
        for p in self.s.params:
            c = theme.PARAM_COLORS.get(p, theme.ACCENT)
            self.main_items[p] = self.pw.plot([], [], pen=pg.mkPen(c, width=2.2), name=p)
            self.mark_items[p] = self.pw.plot([], [], pen=None, symbol="o", symbolSize=9,
                                              symbolBrush=c, symbolPen=pg.mkPen(theme.BG))
        # 4001 pontos x várias curvas: desenhar só ~2 pontos por pixel (envoltória de picos,
        # então o vale da ressonância não some) e só o trecho visível -> animação fluida
        # antialiasing em curvas densas e ruidosas é o que mais pesa (~10x): fica só nas
        # curvas principais quando a animação está parada; durante a animação, desligado.
        for it in [*self.main_items.values(), *(x for v in self.trail_items.values() for x in v)]:
            it.setDownsampling(auto=True, method="peak")
            it.setClipToView(True)
            it.opts["antialias"] = False
        self._set_antialias(not self.timer.isActive())
        self.set_index(self.i)

    def _draw_timeline(self):
        s = self.s
        for p in self.tplots:
            p.clear()
        for p in s.params:
            c = theme.PARAM_COLORS.get(p, theme.ACCENT)
            ft = s.features[p]
            kw = dict(pen=pg.mkPen(c, width=1.6), symbol="o", symbolSize=3, symbolBrush=c,
                      symbolPen=None, connect="finite")
            self.p_freq.plot(s.t, ft.freq_hz / 1e9, **kw)
            self.p_level.plot(s.t, ft.level_db, **kw)
        log = s.temperature_log
        if log is not None:
            st = self.p_temp.plot(log.t, log.temperature_c, pen=pg.mkPen(theme.RED, width=1.4),
                                  connect="finite")
            st.setDownsampling(auto=True, method="peak")
            st.setClipToView(True)
            if np.isfinite(log.setpoint_c).any():
                sp = pg.PlotDataItem(log.t, log.setpoint_c, connect="finite",
                                     pen=pg.mkPen(theme.MUTED, width=1, style=Qt.DashLine))
                self.p_temp.addItem(sp, ignoreBounds=True)
            bad = np.array([x not in ("", "ok") for x in log.status])
            if bad.any():  # leituras com erro de sensor: marcas vermelhas no eixo
                y0 = np.nanmin(log.temperature_c) if np.isfinite(log.temperature_c).any() else 0
                self.p_temp.plot(log.t[bad], np.full(bad.sum(), y0), pen=None, symbol="x",
                                 symbolSize=8, symbolPen=pg.mkPen(theme.RED, width=2))
        self.p_temp.plot(s.t, s.temperature_c, pen=None, symbol="o", symbolSize=4,
                         symbolBrush=theme.RED, symbolPen=None)
        for a, b in s.fast_segments():
            x0 = s.t[a - 1] if a > 0 else s.t[a]
            for p in self.tplots:
                r = pg.LinearRegionItem((x0, s.t[b]), movable=False, brush=pg.mkBrush(*FAST_BRUSH),
                                        pen=pg.mkPen(None))
                r.setZValue(-10)
                p.addItem(r)
        for when, _el, text in s.events:
            for k, p in enumerate(self.tplots):
                p.addItem(pg.InfiniteLine(pos=when, angle=90,
                                          pen=pg.mkPen(theme.AMBER, width=1, style=Qt.DashLine),
                                          label=text if k == 0 else None,
                                          labelOpts={"position": 0.92, "color": theme.AMBER,
                                                     "fill": (21, 24, 29, 200)}))
        self.cursors = []
        for p in self.tplots:
            line = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen("#ffffff", width=1.2),
                                   hoverPen=pg.mkPen(theme.ACCENT, width=2))
            line.setZValue(20)
            line.sigDragged.connect(self._cursor_dragged)
            p.addItem(line)
            self.cursors.append(line)
        for p in self.tplots:
            p.enableAutoRange()

    def _draw_heatmap(self, force: bool = False):
        s = self.s
        if s is None or s.n == 0:
            return
        param = self.combo_heat.currentText()
        pi = s.part_of(self.i, param)
        if pi is None:
            pi = s.part_of(self.i)
        if pi is None:
            return
        if not force and pi == getattr(self, "_heat_key", None):
            return
        self._heat_key = pi
        part = s.parts[pi]
        mat = part.db.get(param)
        for r in self.heat_regions:
            self.hw.removeItem(r)
        self.heat_regions = []
        if mat is None or mat.size == 0:
            self.himg.clear()
            return
        rows = [i for i in range(s.n) if s.locate[i].get(param, (None,))[0] == pi]
        first = rows[0] if rows else 0
        self.himg.setImage(mat, autoLevels=False)
        finite = mat[np.isfinite(mat)]
        # o vale/pico ocupa poucos pontos: usar o extremo real, senão a ressonância satura
        lo, hi = np.percentile(finite, [0.02, 99.8]) if finite.size else (0, 1)
        self.hbar_color.setLevels((float(lo), float(hi if hi > lo else lo + 1)))
        f0, f1 = part.freq_hz[0] / 1e9, part.freq_hz[-1] / 1e9
        self.himg.setRect(QRectF(f0, first, f1 - f0, mat.shape[0]))
        for a, b in s.fast_segments():
            if first <= a < first + mat.shape[0]:
                r = pg.LinearRegionItem((a, b + 1), orientation="horizontal", movable=False,
                                        brush=pg.mkBrush(245, 165, 36, 40),
                                        pen=pg.mkPen((245, 165, 36, 140), width=1))
                r.setZValue(5)
                self.hw.addItem(r)
                self.heat_regions.append(r)
        self.hw.getPlotItem().getViewBox().autoRange()

    def _set_antialias(self, on: bool):
        for it in self.main_items.values():
            if it.opts.get("antialias") != on:
                it.opts["antialias"] = on
                it.update()

    # ================================================================== cursor
    def set_index(self, i: int):
        s = self.s
        if s is None or s.n == 0:
            self.lbl_pos.setText("")
            return
        i = int(max(0, min(int(i), s.n - 1)))
        self.i = i
        self._syncing = True
        try:
            self.slider.setValue(i)
            for line in getattr(self, "cursors", []):
                line.setValue(s.t[i])
        finally:
            self._syncing = False
        phase = self._phase()
        pi = s.part_of(i)
        if pi != self.part_shown:
            self.part_shown = pi
            if self.chk_fixed.isChecked():
                self._reapply_zoom()
            self._draw_heatmap()
        for p, item in self.main_items.items():
            visible = self.chk_params.get(p) is None or self.chk_params[p].isChecked()
            c = s.curve(i, p, phase) if visible else None
            if c is None:
                item.setData([], [])
                self.mark_items[p].setData([], [])
            else:
                item.setData(c[0] / 1e9, c[1])
                fr, lv = s.features[p].freq_hz[i], s.features[p].level_db[i]
                if not phase and np.isfinite(fr) and np.isfinite(lv):
                    self.mark_items[p].setData([fr / 1e9], [lv])
                else:
                    self.mark_items[p].setData([], [])
            for k, tr_item in enumerate(self.trail_items.get(p, []), 1):
                cj = s.curve(i - k, p, phase) if (visible and i - k >= 0) else None
                if cj is None or (pi is not None and s.part_of(i - k) != pi):
                    tr_item.setData([], [])
                else:
                    tr_item.setData(cj[0] / 1e9, cj[1])
        self.hline.setValue(i + 0.5)
        temp = s.temperature_c[i]
        parts = [self.tr("sv_pos", k=int(s.sweep_no[i]), n=int(s.sweep_no[-1])),
                 f"{_hms(s.t[i])} (+{_dur(s.elapsed_s[i])})"]
        if np.isfinite(temp):
            parts.append(f"{temp:.2f} °C")
        title = " · ".join(parts)
        if s.is_fast(i):
            title += f"  <span style='color:{theme.AMBER}; font-weight:600'>● {self.tr('sv_fast_badge')}</span>"
        self.pw.setTitle(title, color=theme.TEXT, size="10pt")
        self.lbl_pos.setText(f"{i + 1} / {s.n}")

    def _cursor_dragged(self, line):
        if self.s is not None and not self._syncing:
            self.pause()
            self.set_index(self.s.nearest(line.value()))

    def _timeline_clicked(self, ev):
        if self.s is None or ev.button() != Qt.LeftButton:
            return
        for p in self.tplots:
            vb = p.getViewBox()
            if vb.sceneBoundingRect().contains(ev.scenePos()):
                x = vb.mapSceneToView(ev.scenePos()).x()
                self.pause()
                self.set_index(self.s.nearest(x))
                return

    def _heat_clicked(self, ev):
        if self.s is None or ev.button() != Qt.LeftButton:
            return
        vb = self.hw.getPlotItem().getViewBox()
        if vb.sceneBoundingRect().contains(ev.scenePos()):
            y = vb.mapSceneToView(ev.scenePos()).y()
            self.pause()
            self.set_index(int(np.floor(y)))

    # ================================================================== escala
    def _apply_range(self):
        s = self.s
        if s is None or s.n == 0:
            return
        pi = s.part_of(self.i)
        if pi is None:
            return
        f = s.parts[pi].freq_hz
        visible = [p for p in s.params if self.chk_params.get(p) is None or self.chk_params[p].isChecked()]
        phase = self._phase()
        key = (phase, tuple(visible))
        if key not in self._range_cache:
            self._range_cache[key] = (-180.0, 180.0) if phase else s.value_range(visible, phase)
        rng = self._range_cache[key]
        vb = self.pw.getPlotItem().getViewBox()
        vb.setXRange(f[0] / 1e9, f[-1] / 1e9, padding=0.01)
        if rng:
            vb.setYRange(rng[0], rng[1], padding=0.04)

    def reset_zoom(self):
        self.zoom_mode = "full"
        if self.chk_fixed.isChecked():
            self._apply_range()
        else:
            self.pw.enableAutoRange()

    def _reapply_zoom(self):
        if self.zoom_mode == "res":
            self.zoom_resonance()
        elif self.chk_fixed.isChecked():
            self._apply_range()
        else:
            self.pw.enableAutoRange()

    def zoom_resonance(self):
        """Enquadra a faixa por onde a ressonância andou nos sweeps que vão ser tocados."""
        s = self.s
        if s is None or s.n == 0:
            return
        self.zoom_mode = "res"
        order = self._play_order() or list(range(s.n))
        pi = s.part_of(self.i)
        order = [i for i in order if s.part_of(i) == pi]
        visible = [p for p in s.params if self.chk_params.get(p) is None or self.chk_params[p].isChecked()]
        track = (s.metadata.get("settings") or {}).get("track_param")
        params = [track] if track in visible else visible
        fr = np.concatenate([s.features[p].freq_hz[order] for p in params]) if params else np.empty(0)
        fr = fr[np.isfinite(fr)]
        if fr.size == 0:
            return
        f = s.parts[pi].freq_hz
        span = f[-1] - f[0]
        lo, hi = float(fr.min()), float(fr.max())
        pad = max(0.6 * (hi - lo), 0.004 * span, 40 * (f[1] - f[0]) if f.size > 1 else 0)
        x0, x1 = max(f[0], lo - pad), min(f[-1], hi + pad)
        self.chk_fixed.blockSignals(True)
        self.chk_fixed.setChecked(True)
        self.chk_fixed.blockSignals(False)
        vb = self.pw.getPlotItem().getViewBox()
        vb.setXRange(x0 / 1e9, x1 / 1e9, padding=0)
        sel = (f >= x0) & (f <= x1)
        phase = self._phase()
        ys = []
        for i in order[:: max(1, len(order) // 200)]:
            for p in visible:
                c = s.curve(i, p, phase)
                if c is not None:
                    ys.append(c[1][sel])
        if ys:
            y = np.concatenate(ys)
            y = y[np.isfinite(y)]
            if y.size:
                vb.setYRange(float(y.min()), float(y.max()), padding=0.06)

    def _y_changed(self):
        self.pw.setLabel("left", self.tr("y_phase") if self._phase() else self.tr("y_db"),
                         **{"color": theme.MUTED, "font-size": "9pt"})
        self.set_index(self.i)
        self._reapply_zoom()

    # ================================================================== animação
    def _play_order(self) -> list[int]:
        s = self.s
        if s is None:
            return []
        scope = self.combo_scope.currentIndex()
        if scope == 1:
            return [i for i in range(s.n) if s.is_fast(i)]
        if scope == 2 and self.segment is not None:
            a, b = self.segment
            return list(range(a, b + 1))
        return list(range(s.n))

    def _scope_changed(self, idx: int):
        if idx == 2 and self.segment is None:
            segs = self.s.fast_segments() if self.s else []
            if segs:
                self.segment = segs[0]
                self.list_fast.setCurrentRow(0)
            else:
                self.combo_scope.setCurrentIndex(0)
                return
        if self.zoom_mode == "res":
            self.zoom_resonance()

    def _pick_segment(self, item: QListWidgetItem):
        seg = item.data(Qt.UserRole)
        if not seg:
            return
        self.segment = tuple(seg)
        self.combo_scope.blockSignals(True)
        self.combo_scope.setCurrentIndex(2)
        self.combo_scope.blockSignals(False)
        self.pause()
        self.set_index(seg[0])
        if self.zoom_mode == "res":
            self.zoom_resonance()

    def _interval_ms(self) -> int:
        return int(1000 / (self.combo_speed.currentData() or 5))

    def _speed_changed(self):
        if self.timer.isActive():
            self.timer.setInterval(self._interval_ms())

    def toggle_play(self):
        if self.timer.isActive():
            self.pause()
        else:
            self.play()

    def play(self):
        order = self._play_order()
        if not order:
            return
        self._order = order
        if self.i not in order or self.i == order[-1]:
            self.set_index(order[0])
        self._set_antialias(False)
        self.timer.start(self._interval_ms())
        self.btn_play.setIcon(_icon("mdi6.pause"))

    def pause(self):
        self.timer.stop()
        self._set_antialias(True)
        self.btn_play.setIcon(_icon("mdi6.play"))

    def _next_in_order(self, order: list[int]) -> int | None:
        k = bisect_right(order, self.i)
        if k < len(order):
            return order[k]
        return order[0] if self.chk_loop.isChecked() else None

    def _tick(self):
        nxt = self._next_in_order(self._order)
        if nxt is None:
            self.pause()
            return
        jump = nxt != self.i + 1
        self.set_index(nxt)
        # pausa curta ao pular de um trecho para outro, para dar para perceber o salto
        self.timer.setInterval(max(700, self._interval_ms()) if jump else self._interval_ms())

    def step(self, d: int):
        self.pause()
        self.set_index(self.i + d)

    def first(self):
        self.pause()
        order = self._play_order()
        self.set_index(order[0] if order else 0)

    def last(self):
        self.pause()
        order = self._play_order()
        self.set_index(order[-1] if order else (self.s.n - 1 if self.s else 0))

    # ================================================================== exportar
    def _ask_path(self, title: str, default: str, filt: str) -> str | None:
        start = os.path.join(self.s.folder, default)
        path, _ = QFileDialog.getSaveFileName(self, title, start, filt)
        return path or None

    def save_png(self):
        if self.s is None:
            return
        path = self._ask_path(self.tr("sv_png"), f"sweep_{int(self.s.sweep_no[self.i]):04d}.png",
                              "PNG (*.png)")
        if path:
            self._frame(self.tabs.currentIndex() == 0).save(path)
            QMessageBox.information(self, self.tr("sv_title"), self.tr("saved", paths=path))

    def save_csv(self):
        if self.s is None:
            return
        path = self._ask_path(self.tr("sv_csv"), f"sweep_{int(self.s.sweep_no[self.i]):04d}.csv",
                              "CSV (*.csv)")
        if path:
            try:
                self.s.sweep_csv(self.i, path)
            except (SessionError, OSError) as e:
                QMessageBox.warning(self, self.tr("sv_title"), str(e))
                return
            QMessageBox.information(self, self.tr("sv_title"), self.tr("saved", paths=path))

    def export_gif(self):
        if self.s is None:
            return
        self.pause()
        dlg = GifDialog(self.tr, self, self.combo_scope.currentIndex(), self.combo_speed.currentData())
        if dlg.exec() != QDialog.Accepted:
            return
        opts = dlg.options()
        self.combo_scope.setCurrentIndex(opts["scope"])
        order = self._play_order()
        if not order:
            QMessageBox.information(self, self.tr("sv_title"), self.tr("sv_gif_nothing"))
            return
        step = 1
        if len(order) > GIF_MAX_FRAMES:
            step = int(np.ceil(len(order) / GIF_MAX_FRAMES))
            QMessageBox.information(self, self.tr("sv_title"),
                                    self.tr("sv_gif_too_many", n=len(order), step=step))
            order = order[::step]
        name = f"{self.s.name}_{['sessao', 'rapidos', 'trecho'][opts['scope']]}.gif"
        path = self._ask_path(self.tr("sv_gif"), name, "GIF (*.gif)")
        if not path:
            return
        try:
            mb = self.render_gif(path, order, opts["fps"], opts["width"], opts["with_timeline"],
                                 interactive=True)
        except _Cancelled:
            return
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, self.tr("sv_title"), f"{type(e).__name__}: {e}")
            return
        QMessageBox.information(self, self.tr("sv_title"), self.tr("sv_gif_done", mb=f"{mb:.1f}", path=path))

    def render_gif(self, path: str, order: list[int], fps: int, width: int | None,
                   with_timeline: bool, interactive: bool = False) -> float:
        """Grava as curvas (e opcionalmente a linha do tempo) de cada sweep de `order`."""
        from PIL import Image

        if with_timeline:
            self.tabs.setCurrentIndex(0)
        keep = self.i
        self._set_antialias(False)
        dlg = None
        if interactive:
            dlg = QProgressDialog(self.tr("sv_gif_rendering"), self.tr("sv_cancel"), 0, len(order), self)
            dlg.setWindowModality(Qt.WindowModal)
            dlg.setMinimumDuration(0)
        frames = []
        try:
            for k, i in enumerate(order):
                self.set_index(i)
                QApplication.processEvents()
                im = self._frame(with_timeline)
                if width and im.width > width:
                    im = im.resize((width, int(im.height * width / im.width)), Image.LANCZOS)
                frames.append(im.quantize(colors=128, method=Image.Quantize.FASTOCTREE))
                if dlg is not None:
                    dlg.setValue(k + 1)
                    if dlg.wasCanceled():
                        raise _Cancelled()
        finally:
            if dlg is not None:
                dlg.close()
            self._set_antialias(not self.timer.isActive())
            self.set_index(keep)
        frames[0].save(path, save_all=True, append_images=frames[1:],
                       duration=int(1000 / max(1, fps)), loop=0, disposal=1)
        return os.path.getsize(path) / 1e6

    def _frame(self, with_timeline: bool):
        """Imagem só dos gráficos (sem barras de botões); com a linha do tempo embaixo."""
        from PIL import Image

        top = _qimage_to_pil(self.pw.grab().toImage())
        if not with_timeline:
            return top
        bottom = _qimage_to_pil(self.glw.grab().toImage())
        if bottom.width != top.width:
            bottom = bottom.resize((top.width, int(bottom.height * top.width / bottom.width)))
        im = Image.new("RGB", (top.width, top.height + bottom.height), theme.PANEL)
        im.paste(top, (0, 0))
        im.paste(bottom, (0, top.height))
        return im

    # ================================================================== janela
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for u in ev.mimeData().urls():
            p = u.toLocalFile()
            if p:
                self.open_session(p if os.path.isdir(p) else os.path.dirname(p))
                break

    def closeEvent(self, ev):
        self.pause()
        self.settings.setValue("viewer/geometry", self.saveGeometry())
        self.tr.unbind(self.retranslate)
        super().closeEvent(ev)


class GifDialog(QDialog):
    def __init__(self, tr, parent, scope: int, fps: int):
        super().__init__(parent)
        self.setWindowTitle(tr("sv_gif_title"))
        form = QFormLayout(self)
        self.scope = QComboBox()
        self.scope.addItems([tr("sv_scope_all"), tr("sv_scope_fast"), tr("sv_scope_seg")])
        self.scope.setCurrentIndex(scope)
        self.content = QComboBox()
        self.content.addItems([tr("sv_gif_curves"), tr("sv_gif_both")])
        self.fps = QSpinBox()
        self.fps.setRange(1, 30)
        self.fps.setValue(int(fps or 5))
        self.fps.setSuffix(" fps")
        self.cmb_width = QComboBox()
        for w in (640, 800, 1024, 1280):
            self.cmb_width.addItem(f"{w} px", w)
        self.cmb_width.addItem(tr("sv_gif_original"), None)
        self.cmb_width.setCurrentIndex(1)
        form.addRow(tr("sv_gif_scope"), self.scope)
        form.addRow(tr("sv_gif_content"), self.content)
        form.addRow(tr("sv_gif_fps"), self.fps)
        form.addRow(tr("sv_gif_width"), self.cmb_width)
        hint = QLabel(tr("sv_gif_hint"), wordWrap=True)
        hint.setProperty("role", "hint")
        form.addRow(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def options(self) -> dict:
        return {"scope": self.scope.currentIndex(), "with_timeline": self.content.currentIndex() == 1,
                "fps": self.fps.value(), "width": self.cmb_width.currentData()}
