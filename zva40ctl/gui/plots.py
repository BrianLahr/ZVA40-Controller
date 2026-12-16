"""Gráficos: espectro, evolução no tempo e mapa (waterfall)."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..models import SweepResult, to_db, to_phase_deg
from . import theme

AXIS_FONT = QFont("Segoe UI", 9)


def _style_plot(pw: pg.PlotWidget) -> None:
    pw.showGrid(x=True, y=True, alpha=0.15)
    for name in ("left", "bottom"):
        ax = pw.getAxis(name)
        ax.setTickFont(AXIS_FONT)
        ax.setPen(pg.mkPen(theme.BORDER))
        ax.setTextPen(pg.mkPen(theme.MUTED))
    pw.getPlotItem().getViewBox().setMenuEnabled(True)


def _label(pw: pg.PlotWidget, side: str, text: str) -> None:
    pw.setLabel(side, text, **{"color": theme.MUTED, "font-size": "9pt"})


class SpectrumView(QWidget):
    """Curvas |S| ou fase em função da frequência, com marcador na ressonância."""

    def __init__(self, tr):
        super().__init__()
        self.tr = tr
        self.curves: list[tuple[SweepResult, str]] = []  # (resultado, cor)
        self.live: SweepResult | None = None
        self.kind = "min"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        bar = QHBoxLayout()
        self.lbl_show = QLabel()
        self.combo = QComboBox()
        self.combo.addItems(["dB", "°"])
        self.combo.currentIndexChanged.connect(self.redraw)
        self.btn_zoom = QPushButton()
        self.btn_zoom.setProperty("kind", "flat")
        bar.addWidget(self.lbl_show)
        bar.addWidget(self.combo)
        bar.addStretch()
        bar.addWidget(self.btn_zoom)
        lay.addLayout(bar)

        self.pw = pg.PlotWidget()
        _style_plot(self.pw)
        self.legend = self.pw.addLegend(offset=(-10, 10), labelTextColor=theme.TEXT)
        self.btn_zoom.clicked.connect(lambda: self.pw.enableAutoRange())
        lay.addWidget(self.pw)
        tr.bind(self.retranslate)

    def retranslate(self):
        self.lbl_show.setText(self.tr("show"))
        self.combo.setItemText(0, self.tr("y_db"))
        self.combo.setItemText(1, self.tr("y_phase"))
        self.btn_zoom.setText(self.tr("reset_zoom"))
        _label(self.pw, "bottom", self.tr("freq_axis"))
        _label(self.pw, "left", self.tr("y_db") if self.combo.currentIndex() == 0 else self.tr("y_phase"))

    # ------------------------------------------------------------------ API
    def add_curve(self, r: SweepResult, hold: bool) -> None:
        if not hold:
            self.curves.clear()
        self.live = None
        color = theme.TRACE_COLORS[len(self.curves) % len(theme.TRACE_COLORS)]
        self.curves.append((r, color))
        self.redraw()

    def set_live(self, r: SweepResult) -> None:
        self.live = r
        self.curves.clear()
        self.redraw()

    def clear(self) -> None:
        self.curves.clear()
        self.live = None
        self.redraw()

    # ---------------------------------------------------------------- desenho
    def redraw(self) -> None:
        self.pw.clear()
        self.legend.clear()
        phase = self.combo.currentIndex() == 1
        _label(self.pw, "left", self.tr("y_phase") if phase else self.tr("y_db"))
        items = [(self.live, None)] if self.live is not None else self.curves
        multi_param = len({p for r, _ in items for p in r.traces}) > 1
        for r, color in items:
            for i, (p, z) in enumerate(r.traces.items()):
                c = color or theme.PARAM_COLORS.get(p, theme.ACCENT)
                y = to_phase_deg(z) if phase else to_db(z)
                style = Qt.SolidLine if (i == 0 or color is None) else Qt.DashLine
                name = p if r.label == "" or self.live is not None else (
                    f"{r.label} · {p}" if multi_param else r.label)
                self.pw.plot(r.freq_hz / 1e9, y, pen=pg.mkPen(c, width=2, style=style), name=name)
                ex = r.features.get(p)
                if ex is not None and not phase:
                    self.pw.plot([ex.freq_hz / 1e9], [ex.level_db], pen=None, symbol="o",
                                 symbolSize=8, symbolBrush=c, symbolPen=pg.mkPen(theme.BG))


class EvolutionView(QWidget):
    """Ressonância, nível e temperatura ao longo do tempo, com eventos marcados."""

    def __init__(self, tr):
        super().__init__()
        self.tr = tr
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        bar = QHBoxLayout()
        bar.addStretch()
        self.btn_zoom = QPushButton()
        self.btn_zoom.setProperty("kind", "flat")
        bar.addWidget(self.btn_zoom)
        lay.addLayout(bar)

        self.glw = pg.GraphicsLayoutWidget()
        lay.addWidget(self.glw)
        self.p_freq = self.glw.addPlot(row=0, col=0, axisItems={"bottom": pg.DateAxisItem()})
        self.p_level = self.glw.addPlot(row=1, col=0, axisItems={"bottom": pg.DateAxisItem()})
        self.p_temp = self.glw.addPlot(row=2, col=0, axisItems={"bottom": pg.DateAxisItem()})
        self.plots = (self.p_freq, self.p_level, self.p_temp)
        for p in self.plots:
            p.showGrid(x=True, y=True, alpha=0.15)
            for name in ("left", "bottom"):
                ax = p.getAxis(name)
                ax.setTickFont(AXIS_FONT)
                ax.setPen(pg.mkPen(theme.BORDER))
                ax.setTextPen(pg.mkPen(theme.MUTED))
            p.getAxis("left").setWidth(70)
        self.p_level.setXLink(self.p_freq)
        self.p_temp.setXLink(self.p_freq)
        self.legend = self.p_freq.addLegend(offset=(-10, 10), labelTextColor=theme.TEXT)
        self.btn_zoom.clicked.connect(lambda: [p.enableAutoRange() for p in self.plots])
        self.reset()
        tr.bind(self.retranslate)

    def retranslate(self):
        self.btn_zoom.setText(self.tr("reset_zoom"))
        for p, key in ((self.p_freq, "res_freq"), (self.p_level, "res_level"),
                       (self.p_temp, "temp_axis")):
            p.setLabel("left", self.tr(key), **{"color": theme.MUTED, "font-size": "9pt"})
        self.p_temp.setLabel("bottom", self.tr("time_axis"), **{"color": theme.MUTED, "font-size": "9pt"})

    def reset(self):
        for p in self.plots:
            p.clear()
        self.legend.clear()
        self.t: list[float] = []
        self.temp: list[float] = []
        self.f: dict[str, list[float]] = {}
        self.l: dict[str, list[float]] = {}
        self.items: dict[str, tuple] = {}
        # leitura contínua da porta serial (~1 Hz): linha fina; meta: tracejada
        self.ts_t: list[float] = []
        self.ts_temp: list[float] = []
        self.ts_sp: list[float] = []
        self.stream_item = self.p_temp.plot([], [], pen=pg.mkPen(theme.RED, width=1.5))
        # a meta não entra no zoom automático (senão -20 °C achata a curva perto de 4 °C)
        self.setpoint_item = pg.PlotDataItem([], [], pen=pg.mkPen(theme.MUTED, width=1,
                                                                  style=Qt.DashLine))
        self.p_temp.addItem(self.setpoint_item, ignoreBounds=True)
        for it in (self.stream_item, self.setpoint_item):
            it.setClipToView(True)
            it.setDownsampling(auto=True, method="peak")
        # temperatura atribuída a cada sweep: pontos
        self.temp_item = self.p_temp.plot([], [], pen=None,
                                          symbol="o", symbolSize=5, symbolBrush=theme.RED)
        self.fast_regions = None
        self.fast_start = 0.0

    def add(self, r: SweepResult) -> None:
        t = r.timestamp.timestamp()
        self.t.append(t)
        self.temp.append(np.nan if r.temperature_c is None else r.temperature_c)
        for p, ex in r.features.items():
            if p.startswith("_"):
                continue
            if p not in self.items:
                c = theme.PARAM_COLORS.get(p, theme.ACCENT)
                kw = dict(pen=pg.mkPen(c, width=2), symbol="o", symbolSize=4, symbolBrush=c)
                self.items[p] = (self.p_freq.plot([], [], name=p, **kw),
                                 self.p_level.plot([], [], **kw))
                pad = [np.nan] * (len(self.t) - 1)
                self.f[p], self.l[p] = list(pad), list(pad)
            self.f[p].append(np.nan if ex is None else ex.freq_hz / 1e9)
            self.l[p].append(np.nan if ex is None else ex.level_db)
        tt = np.array(self.t)
        for p, (fi, li) in self.items.items():
            while len(self.f[p]) < len(self.t):  # parâmetro sem dado neste sweep
                self.f[p].append(np.nan)
                self.l[p].append(np.nan)
            fi.setData(tt, np.array(self.f[p]), connect="finite")
            li.setData(tt, np.array(self.l[p]), connect="finite")
        self.temp_item.setData(tt, np.array(self.temp), connect="finite")
        # faixa sombreada cobrindo cada trecho em modo rápido
        if r.mode == "fast":
            if self.fast_regions is None:
                self.fast_start = self.t[-2] if len(self.t) > 1 else t
                self.fast_regions = []
                for p in self.plots:
                    region = pg.LinearRegionItem((self.fast_start, t), movable=False,
                                                 brush=pg.mkBrush(245, 165, 36, 30),
                                                 pen=pg.mkPen(None))
                    region.setZValue(-10)
                    p.addItem(region)
                    self.fast_regions.append(region)
            for region in self.fast_regions:
                region.setRegion((self.fast_start, t))
        else:
            self.fast_regions = None

    def add_temperature(self, when_ts: float, temperature_c, setpoint_c) -> None:
        """Uma leitura da porta serial (chamada ~1 vez por segundo)."""
        self.ts_t.append(when_ts)
        self.ts_temp.append(np.nan if temperature_c is None else temperature_c)
        self.ts_sp.append(np.nan if setpoint_c is None else setpoint_c)
        tt = np.array(self.ts_t)
        self.stream_item.setData(tt, np.array(self.ts_temp), connect="finite")
        if np.isfinite(self.ts_sp).any():
            self.setpoint_item.setData(tt, np.array(self.ts_sp), connect="finite")

    def add_event(self, when_ts: float, text: str) -> None:
        for i, p in enumerate(self.plots):
            line = pg.InfiniteLine(pos=when_ts, angle=90,
                                   pen=pg.mkPen(theme.AMBER, width=1, style=Qt.DashLine),
                                   label=text if i == 0 else None,
                                   labelOpts={"position": 0.9, "color": theme.AMBER,
                                              "fill": (21, 24, 29, 200)})
            p.addItem(line)


class MapView(QWidget):
    """Waterfall: |S| (dB) do parâmetro acompanhado, um sweep por linha."""

    MAX_ROWS = 600

    def __init__(self, tr):
        super().__init__()
        self.tr = tr
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.pw = pg.PlotWidget()
        _style_plot(self.pw)
        self.img = pg.ImageItem(axisOrder="row-major")
        self.pw.addItem(self.img)
        self.cbar = pg.ColorBarItem(colorMap=pg.colormap.get("viridis"), interactive=False,
                                    width=12)
        self.cbar.setImageItem(self.img, insert_in=self.pw.getPlotItem())
        lay.addWidget(self.pw)
        self.param = "S21"
        self.reset()
        tr.bind(self.retranslate)

    def retranslate(self):
        _label(self.pw, "bottom", self.tr("freq_axis"))
        _label(self.pw, "left", self.tr("map_y"))

    def reset(self, param: str | None = None):
        if param:
            self.param = param
        self.rows: list[np.ndarray] = []
        self.freq = None
        self.first_index = 1
        self.img.clear()

    def add(self, r: SweepResult) -> None:
        z = r.traces.get(self.param)
        if z is None:
            return
        if self.freq is None or self.freq.shape != r.freq_hz.shape or not np.allclose(self.freq, r.freq_hz):
            self.rows = []
            self.freq = r.freq_hz
            self.first_index = r.sweep_index
        self.rows.append(to_db(z))
        if len(self.rows) > self.MAX_ROWS:
            self.rows.pop(0)
            self.first_index += 1
        data = np.vstack(self.rows)
        lo, hi = np.nanpercentile(data, [1, 99.5])
        self.img.setImage(data, autoLevels=False)
        self.cbar.setLevels((lo, hi if hi > lo else lo + 1))
        f0, f1 = self.freq[0] / 1e9, self.freq[-1] / 1e9
        self.img.setRect(QRectF(f0, self.first_index, f1 - f0, len(self.rows)))
