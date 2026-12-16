"""Leitura da temperatura do Arduino pela porta serial (sem hardware)."""

import csv
import os
import threading
import time

from PySide6.QtCore import Qt

import zva40ctl  # noqa: F401
from zva40ctl.acquisition.scheduler import AdaptiveConfig
from zva40ctl.acquisition.serial_monitor import (SerialTemperatureMonitor, SimulatedArduino,
                                                 parse_line)
from zva40ctl.acquisition.temperature import TemperatureConfig, parse_temperature
from zva40ctl.acquisition.worker import AcquisitionSettings, InstrumentWorker
from zva40ctl.driver import SIM_ADDRESS
from zva40ctl.driver.simulator import SimulatedZVA40

LINE = "Meta: -20.00 C | Atual: 3.94 C | PWM Aplicado: 128.00"


def test_parse_arduino_line():
    r = parse_line(LINE)
    assert (r.temperature_c, r.setpoint_c, r.pwm, r.status) == (3.94, -20.0, 128.0, "ok")
    # a versão antiga pegava o primeiro número (a meta); agora pega o valor 'Atual'
    assert parse_temperature(LINE) == 3.94


def test_parse_sensor_error_and_invalid_values():
    r = parse_line("Erro na leitura do sensor. Desligando Peltier.")
    assert r.status == "sensor_error" and r.temperature_c is None
    assert parse_line("Meta: -20.00 C | Atual: -127.00 C | PWM Aplicado: 0.00").status == "sensor_error"
    assert parse_line("Meta: -20.00 C | Atual: 85.00 C | PWM Aplicado: 0.00").status == "sensor_error"


def test_parse_other_formats_and_garbage():
    assert parse_line("23.5").temperature_c == 23.5
    assert parse_line("23,5 °C").temperature_c == 23.5
    assert parse_line("T= 3,75 C").temperature_c == 3.75
    assert parse_line("Output: 128") is None   # 't:' no fim de outra palavra não é temperatura
    assert parse_line("PWM Aplicado: 1").temperature_c is None
    assert parse_line("") is None
    assert parse_line("iniciando...") is None


def _wait(cond, timeout=10.0):
    t_end = time.time() + timeout
    while not cond() and time.time() < t_end:
        time.sleep(0.01)
    return cond()


def test_monitor_reads_skips_partial_line_and_feeds_sinks():
    got = []
    m = SerialTemperatureMonitor(serial_factory=lambda p, b: SimulatedArduino(period_s=0.02))
    m.add_sink(got.append)
    m.start("SIM", 9600)
    try:
        assert _wait(lambda: len(got) >= 5)
        assert all(r.temperature_c is not None for r in got)  # o pedaço inicial foi descartado
        assert m.current() is not None and m.state == "ok"
        assert got[0].setpoint_c == -20.0
    finally:
        m.stop()
    assert not m.running and m.state == "closed"


def test_monitor_sensor_error_makes_temperature_unknown():
    states = []
    m = SerialTemperatureMonitor(
        on_state=lambda s, msg: states.append(s),
        serial_factory=lambda p, b: SimulatedArduino(period_s=0.02, fail_sensor_after=3,
                                                     sensor_error_lines=1000))
    m.start("SIM")
    try:
        assert _wait(lambda: "sensor_error" in states)
        assert m.current() is None
    finally:
        m.stop()


def test_monitor_stale_reading_is_none():
    m = SerialTemperatureMonitor(serial_factory=lambda p, b: SimulatedArduino(period_s=0.5))
    m.start("SIM")
    try:
        assert _wait(lambda: m.current() is not None)
        time.sleep(0.1)
        assert m.current(max_age_s=0.05) is None
    finally:
        m.stop()


def test_monitor_reconnects_after_usb_unplugged():
    opened = []

    def factory(port, baud):
        opened.append(1)
        return SimulatedArduino(period_s=0.02, drop_after=4 if len(opened) == 1 else None)

    states = []
    m = SerialTemperatureMonitor(on_state=lambda s, msg: states.append(s), serial_factory=factory)
    m.start("SIM")
    try:
        assert _wait(lambda: len(opened) >= 2 and m.state == "ok", timeout=15)
        assert "lost" in states and m.stats.reconnects >= 1
    finally:
        m.stop()


def test_monitor_port_that_does_not_exist():
    states = []
    m = SerialTemperatureMonitor(on_state=lambda s, msg: states.append(s))
    m.start("COM250")
    try:
        assert _wait(lambda: "lost" in states)
        assert m.current() is None
    finally:
        m.stop()


def test_session_records_arduino_temperature(tmp_path):
    w = InstrumentWorker()
    w.simulator = SimulatedZVA40(realtime=False)
    w.connect_instrument(SIM_ADDRESS, False)
    mon = SerialTemperatureMonitor(serial_factory=lambda p, b: SimulatedArduino(
        period_s=0.02, start_c=6.0, setpoint_c=-20.0, tau_s=2.0, fail_sensor_after=30,
        sensor_error_lines=5))
    mon.start("SIM")
    w.temperature_monitor = mon
    assert _wait(lambda: mon.current() is not None)
    done, finished, errors = [], [], []
    w.sweep_done.connect(done.append, Qt.DirectConnection)
    w.error.connect(errors.append, Qt.DirectConnection)
    w.continuous_finished.connect(lambda f, n: finished.append((f, n)), Qt.DirectConnection)
    s = AcquisitionSettings(out_dir=str(tmp_path), session_name="gelo arduino",
                            adaptive=AdaptiveConfig(False, 0.1, 0.1, 1e6, 1.0, 2),
                            temperature=TemperatureConfig(source="serial", serial_port="SIM"))
    t = threading.Thread(target=w.run_continuous, args=(s,))
    t.start()
    try:
        assert _wait(lambda: len(done) >= 5 and mon.stats.sensor_errors >= 5
                     and mon.stats.readings >= 35, timeout=20)
        time.sleep(0.3)
    finally:
        w.request_stop()
        t.join(10)
        mon.stop()
    assert not errors
    folder, n = finished[0]
    rows = list(csv.DictReader(open(os.path.join(folder, "temperature.csv"), encoding="utf-8")))
    assert len(rows) >= 10
    good = [r for r in rows if r["status"] == "ok"]
    assert good and all(r["temperature_C"] and r["setpoint_C"] == "-20.00" and r["pwm"] for r in good)
    assert any(r["status"] == "sensor_error" and r["temperature_C"] == "" for r in rows)
    # a temperatura dos sweeps vem do Arduino
    feats = list(csv.DictReader(open(os.path.join(folder, "features.csv"), encoding="utf-8")))
    assert feats[0]["temperature_C"] and float(feats[0]["temperature_C"]) < 6.0
    ev = open(os.path.join(folder, "events.csv"), encoding="utf-8").read()
    assert "ERRO no sensor" in ev and "voltou a responder" in ev
    # depois da sessão, o monitor não escreve mais no arquivo
    assert not mon._sinks
