"""Testes sem VNA: driver contra o simulador, indicadores, agendador, gravação e worker."""

import csv
import json
import os
import threading
import time

import numpy as np
import pytest
from PySide6.QtCore import Qt

import zva40ctl  # noqa: F401  (define o binding Qt)
from zva40ctl.acquisition.features import find_extremum
from zva40ctl.acquisition.scheduler import AdaptiveConfig, AdaptiveScheduler
from zva40ctl.acquisition.temperature import TemperatureConfig, parse_temperature
from zva40ctl.acquisition.worker import AcquisitionSettings, InstrumentWorker
from zva40ctl.driver import SIM_ADDRESS, ZVA40, CommError
from zva40ctl.driver.simulator import SimulatedZVA40
from zva40ctl.models import SweepConfig, to_db


@pytest.fixture
def sim():
    return SimulatedZVA40(realtime=False)


@pytest.fixture
def vna(sim):
    return ZVA40.open(SIM_ADDRESS, simulator=sim)


# ------------------------------------------------------------------ driver
def test_idn_and_config(vna):
    assert "ZVA40" in vna.idn()
    cfg = vna.read_config()
    assert cfg.points == 1001 and cfg.start_hz == 1e9


def test_apply_config_reports_clipping(vna):
    actual, errs = vna.apply_config(SweepConfig(2e9, 3e9, 201, 25.0, 1e3))
    assert actual.points == 201 and actual.start_hz == 2e9
    assert actual.power_dbm == 10.0          # o simulador limita a +10 dBm
    assert any("-222" in e for e in errs)     # e o erro aparece


def test_prepare_creates_own_traces_and_keeps_user_trace(vna, sim):
    vna.prepare(("S11", "S21"))
    assert "Trc1" in sim.traces               # traço do usuário intacto
    assert sim.traces["ZCTL_S11"] == "S11" and sim.traces["ZCTL_S21"] == "S21"
    assert sim.continuous is False


def test_measure_returns_complex_traces(vna):
    freq = vna.prepare(("S11", "S21"))
    data = vna.measure(("S11", "S21"))
    assert freq.size == 1001
    for z in data.values():
        assert np.iscomplexobj(z) and z.size == freq.size
    ex = find_extremum(freq, to_db(data["S21"]), "min")
    f0, _ = SimulatedZVA40(realtime=False).resonance(0)
    assert abs(ex.freq_hz - f0) < 5e6         # acha a ressonância simulada


def test_binary_transfer(sim):
    vna = ZVA40.open(SIM_ADDRESS, simulator=sim, binary=True)
    freq = vna.prepare(("S21",))
    z = vna.measure(("S21",))["S21"]
    assert z.size == freq.size == 1001


def test_cal_status(vna, sim):
    assert vna.cal_info().status == "ok"
    vna.apply_config(SweepConfig(2e9, 3e9, 1001, 0, 1e4))
    assert vna.cal_info().status == "interpolated"
    vna.apply_config(SweepConfig(0.5e9, 3e9, 1001, 0, 1e4))
    assert vna.cal_info().status == "off"
    sim.corr = False
    assert vna.cal_info().status == "off"


def test_timeout_becomes_commerror(vna, sim):
    sim.fail_next = 1
    with pytest.raises(CommError):
        vna.idn()
    assert "ZVA40" in vna.idn()


def test_unknown_query_is_handled(vna, sim):
    """Firmware sem SENS1:CORR:DATA:PAR? -> status 'on_unverified', sem travar."""
    orig = sim._handle

    def no_cal_par(cmd, query):
        if cmd.upper().startswith("SENS1:CORR:DATA:PAR"):
            return None if query else ""
        return orig(cmd, query)

    sim._handle = no_cal_par
    assert vna.cal_info().status == "on_unverified"
    assert vna.cal_config() is None
    assert "ZVA40" in vna.idn()               # a fila de erros foi limpa


# ---------------------------------------------------------------- features
def test_parabolic_interpolation_beats_grid():
    f = np.linspace(1e9, 2e9, 101)            # passo de 10 MHz
    true_f0 = 1.503e9
    y = -20 + 1e-15 * (f - true_f0) ** 2
    ex = find_extremum(f, y, "min")
    assert abs(ex.freq_hz - true_f0) < 1e5    # muito melhor que o passo


def test_extremum_max_and_window():
    f = np.linspace(0, 10, 11)
    y = np.array([0, 1, 5, 1, 0, 0, 0, 0, 9, 0, 0], float)
    assert find_extremum(f, y, "max").freq_hz == pytest.approx(8, abs=0.5)
    assert find_extremum(f, y, "max", fmax_hz=5).freq_hz == pytest.approx(2, abs=0.5)


# --------------------------------------------------------------- scheduler
class _E:
    def __init__(self, f, l=-20.0):
        self.freq_hz, self.level_db = f, l


def test_scheduler_enters_and_leaves_fast_mode():
    s = AdaptiveScheduler(AdaptiveConfig(True, 60, 10, 1e6, 1.0, 3))
    assert s.update(_E(2.0e9))[0] == 60
    assert s.update(_E(2.0e9 + 1e5))[0] == 60          # variação pequena
    interval, entered = s.update(_E(2.0e9 + 5e6))      # salto
    assert interval == 10 and entered
    for _ in range(2):
        assert s.update(_E(2.0e9 + 5e6))[0] == 10       # ainda segurando
    assert s.update(_E(2.0e9 + 5e6))[0] == 60          # 3 calmos -> normal


def test_scheduler_disabled_is_fixed():
    s = AdaptiveScheduler(AdaptiveConfig(False, 30, 5, 1, 0.1, 1))
    for f in (1e9, 2e9, 3e9):
        assert s.update(_E(f))[0] == 30


def test_parse_temperature():
    assert parse_temperature("T= 3,75 C") == 3.75
    assert parse_temperature("-1.2") == -1.2
    assert parse_temperature("erro") is None


# ------------------------------------------------------------------ worker
def _run_worker(tmp_path, sim, sweeps=4, fail_next=0, **kw):
    w = InstrumentWorker()
    w.simulator = sim
    errors, done = [], []
    w.error.connect(errors.append, Qt.DirectConnection)
    def on_sweep(r):
        done.append(r)
        if len(done) == 1 and fail_next:
            sim.fail_next = fail_next  # falhas no meio da sessão
    w.sweep_done.connect(on_sweep, Qt.DirectConnection)
    w.connect_instrument(SIM_ADDRESS, False)
    s = AcquisitionSettings(out_dir=str(tmp_path), session_name="teste gelo",
                            adaptive=AdaptiveConfig(True, 0.05, 0.01, 1e6, 1.0, 2),
                            temperature=TemperatureConfig(source="manual"), **kw)
    w.manual_temperature.set(3.9)
    finished = []
    w.continuous_finished.connect(lambda folder, n: finished.append((folder, n)), Qt.DirectConnection)
    t = threading.Thread(target=w.run_continuous, args=(s,))
    t.start()
    t_end = time.time() + 20
    while len(done) < sweeps + (1 if fail_next else 0) and time.time() < t_end:
        time.sleep(0.01)
    w.add_event("gelo começou")
    time.sleep(0.1)
    w.request_stop()
    t.join(10)
    assert not t.is_alive()
    return w, done, finished, errors


def test_continuous_session_files(tmp_path, sim):
    w, done, finished, errors = _run_worker(tmp_path, sim)
    assert not errors
    folder, n = finished[0]
    assert n >= 4
    files = set(os.listdir(folder))
    assert {"metadata.json", "features.csv", "events.csv", "session.log",
            "S11_dB.csv", "S11_phase_deg.csv", "S21_dB.csv", "S21_phase_deg.csv"} <= files
    with open(os.path.join(folder, "S21_dB.csv"), encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert len(rows) == n + 1 and len(rows[0]) == 3 + 1001
    assert rows[1][2] == "3.900"                       # temperatura manual gravada
    with open(os.path.join(folder, "events.csv"), encoding="utf-8") as f:
        assert "gelo começou" in f.read()
    meta = json.load(open(os.path.join(folder, "metadata.json"), encoding="utf-8"))
    assert meta["sweeps"] == n and "SIMULADOR" in meta["instrument"]["idn"]
    assert meta["calibration_at_start"]["status"] == "ok"


def test_continuous_survives_timeouts(tmp_path, sim):
    w, done, finished, errors = _run_worker(tmp_path, sim, sweeps=3, fail_next=2)
    assert not errors
    assert finished[0][1] >= 3


def test_continuous_reconnects_after_loss(tmp_path, sim):
    # mais falhas que as novas tentativas -> reconexão
    w, done, finished, errors = _run_worker(tmp_path, sim, sweeps=2, fail_next=8, max_retries=2)
    assert not errors and finished[0][1] >= 2
    ev = open(os.path.join(finished[0][0], "events.csv"), encoding="utf-8").read()
    assert "Reconectado" in ev


def test_frequency_change_rolls_over(tmp_path, sim):
    w = InstrumentWorker()
    w.simulator = sim
    w.connect_instrument(SIM_ADDRESS, False)
    s = AcquisitionSettings(out_dir=str(tmp_path),
                            adaptive=AdaptiveConfig(False, 0.02, 0.02, 1, 1, 1))
    done = []
    w.sweep_done.connect(done.append, Qt.DirectConnection)
    t = threading.Thread(target=w.run_continuous, args=(s,))
    t.start()
    while len(done) < 2:
        time.sleep(0.01)
    with sim.lock:
        sim.points = 501              # alguém mexeu no VNA
    n0 = len(done)
    while len(done) < n0 + 2:
        time.sleep(0.01)
    w.request_stop()
    t.join(10)
    folder = w.writer.folder if w.writer else os.path.join(tmp_path, os.listdir(tmp_path)[0])
    assert os.path.exists(os.path.join(folder, "S21_dB_part2.csv"))


def test_single_measurement_and_save(tmp_path, sim):
    from zva40ctl.storage.writer import save_curves

    w = InstrumentWorker()
    w.simulator = sim
    out = []
    w.single_done.connect(out.append, Qt.DirectConnection)
    w.connect_instrument(SIM_ADDRESS, False)
    w.measure_single(AcquisitionSettings(label="ar"))
    w.measure_single(AcquisitionSettings(label="agua", params=("S21",)))
    assert len(out) == 2 and set(out[0].traces) == {"S11", "S21"}
    assert sim.continuous is True     # a tela do VNA volta a atualizar
    paths = save_curves(str(tmp_path / "curvas.csv"), out, {"x": 1})
    rows = list(csv.reader(open(paths[0], encoding="utf-8")))
    assert rows[0] == ["frequency_Hz", "ar_S11_dB", "ar_S11_deg", "ar_S21_dB", "ar_S21_deg",
                       "agua_S21_dB", "agua_S21_deg"]
    assert os.path.exists(str(tmp_path / "curvas.json"))


def test_continuous_start_retries(tmp_path, sim):
    w = InstrumentWorker()
    w.simulator = sim
    errors, done = [], []
    w.error.connect(errors.append, Qt.DirectConnection)
    w.sweep_done.connect(done.append, Qt.DirectConnection)
    w.connect_instrument(SIM_ADDRESS, False)
    sim.fail_next = 2                 # falhas ao preparar a sessão
    s = AcquisitionSettings(out_dir=str(tmp_path),
                            adaptive=AdaptiveConfig(False, 0.02, 0.02, 1, 1, 1))
    t = threading.Thread(target=w.run_continuous, args=(s,))
    t.start()
    t_end = time.time() + 15
    while len(done) < 2 and time.time() < t_end:
        time.sleep(0.01)
    w.request_stop()
    t.join(10)
    assert not errors and len(done) >= 2


def test_connection_hint():
    from zva40ctl.driver.zva40 import connection_hint
    assert "GPIB0" in connection_hint("VI_ERROR_INTF_NUM_NCONFIG (-1073807195): The interface ...")
    assert "endereço" in connection_hint("VI_ERROR_RSRC_NFOUND (-1073807343)")
    assert connection_hint("qualquer outra coisa") == ""
