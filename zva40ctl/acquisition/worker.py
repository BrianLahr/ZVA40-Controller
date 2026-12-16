"""Worker que conversa com o VNA numa thread própria.

Todo acesso ao instrumento passa por aqui, numa única thread, então nunca há
dois comandos GPIB ao mesmo tempo. A interface chama os slots por sinais
(conexão enfileirada). Parar e marcar eventos usam métodos thread-safe, que
funcionam mesmo com a medição contínua em andamento.
"""

from __future__ import annotations

import logging
import platform
import queue
import threading
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime

import numpy as np
from PySide6.QtCore import QObject, Signal, Slot

from .. import __version__
from ..driver import ZVA40, CommError, InstrumentError, SIM_ADDRESS
from ..driver.simulator import SimulatedZVA40
from ..models import SweepConfig, SweepResult, to_db
from ..storage.writer import SessionWriter
from .features import find_extremum
from .scheduler import AdaptiveConfig, AdaptiveScheduler
from .temperature import ManualTemperature, TemperatureConfig, open_source

log = logging.getLogger(__name__)


@dataclass
class AcquisitionSettings:
    sweep: SweepConfig = field(default_factory=SweepConfig)
    apply_to_instrument: bool = False  # False = usa o estímulo atual do VNA
    params: tuple[str, ...] = ("S11", "S21")
    adaptive: AdaptiveConfig = field(default_factory=AdaptiveConfig)
    track_param: str = "S21"
    track_kinds: dict = field(default_factory=lambda: {"S11": "max", "S21": "min"})
    out_dir: str = ""
    session_name: str = "sessao"
    notes: str = ""
    temperature: TemperatureConfig = field(default_factory=TemperatureConfig)
    max_retries: int = 3
    label: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["params"] = list(self.params)
        return d


class InstrumentWorker(QObject):
    # estado da conexão
    connected = Signal(object)            # InstrumentState
    disconnected = Signal()
    resources_listed = Signal(list)
    config_read = Signal(object, str)     # SweepConfig, origem ('vna' | 'cal')
    cal_status = Signal(object)           # CalInfo
    comm_state = Signal(str)              # 'ok' | 'retrying' | 'lost'
    # medição
    busy = Signal(bool)
    single_done = Signal(object)          # SweepResult
    sweep_done = Signal(object)           # SweepResult
    continuous_started = Signal(str)      # pasta da sessão
    continuous_finished = Signal(str, int)
    next_sweep = Signal(float, str)       # instante (time.time()) do próximo sweep, modo
    # mensagens
    log_msg = Signal(str, str)            # nível, texto
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.vna: ZVA40 | None = None
        self.address = ""
        self.simulator: SimulatedZVA40 | None = None
        self.state = None
        self._stop = threading.Event()
        self._events: queue.Queue[tuple[datetime, str]] = queue.Queue()
        self.manual_temperature = ManualTemperature()
        self.temperature_monitor = None  # SerialTemperatureMonitor (pertence à interface)
        self.writer: SessionWriter | None = None
        self.binary = False
        self._t0_wall: datetime | None = None

    # ----------------------------------------------------------- thread-safe
    def request_stop(self) -> None:
        self._stop.set()

    def add_event(self, text: str) -> None:
        self._events.put((datetime.now(), text))

    # ----------------------------------------------------------------- log
    def _log(self, level: str, msg: str) -> None:
        getattr(log, {"warn": "warning"}.get(level, level), log.info)(msg)
        self.log_msg.emit(level, msg)
        if self.writer:
            self.writer.log(f"{datetime.now().isoformat(timespec='seconds')} [{level}] {msg}")

    # ------------------------------------------------------------- conexão
    @Slot()
    def list_resources(self) -> None:
        found = []
        try:
            import pyvisa

            found = list(pyvisa.ResourceManager().list_resources())
        except Exception as e:
            self._log("warn", f"VISA indisponível ({e}). Só o simulador funciona.")
        self.resources_listed.emit(found)

    @Slot(str, bool)
    def connect_instrument(self, address: str, binary: bool = False) -> None:
        self.busy.emit(True)
        try:
            self._open(address, binary)
            self.state = self.vna.state()
            self.connected.emit(self.state)
            self.comm_state.emit("ok")
            self._log("info", f"Conectado: {self.state.idn} ({address})")
            if self.state.averaging_on:
                self._log("warn", "O averaging do VNA está LIGADO: cada sweep vai demorar "
                                  "mais e transições rápidas ficam suavizadas.")
            cfg = self.vna.read_config()
            self.config_read.emit(cfg, "vna")
            self.cal_status.emit(self.vna.cal_info(cfg))
            self._report_errors("conexão")
        except InstrumentError as e:
            self._close_quietly()
            self.error.emit(f"Falha ao conectar em {address}:\n{e}")
        finally:
            self.busy.emit(False)

    def _open(self, address: str, binary: bool) -> None:
        self._close_quietly()
        if address.upper().startswith("SIM"):
            if self.simulator is None or self.simulator.closed:
                self.simulator = SimulatedZVA40()
            sim = self.simulator
            sim.closed = False
            self.vna = ZVA40.open(SIM_ADDRESS, simulator=sim, binary=binary)
        else:
            self.vna = ZVA40.open(address, binary=binary)
        self.address = address
        self.binary = binary

    def _close_quietly(self) -> None:
        if self.vna is not None:
            try:
                self.vna.close()
            except Exception:
                pass
        self.vna = None

    @Slot()
    def disconnect_instrument(self) -> None:
        self._close_quietly()
        self.disconnected.emit()
        self._log("info", "Desconectado. O VNA voltou ao sweep contínuo e ao painel frontal.")

    @Slot()
    def read_vna_config(self) -> None:
        if not self._require():
            return
        try:
            cfg = self.vna.read_config()
            self.config_read.emit(cfg, "vna")
            self.cal_status.emit(self.vna.cal_info(cfg))
        except InstrumentError as e:
            self.error.emit(str(e))

    @Slot()
    def read_cal_config(self) -> None:
        if not self._require():
            return
        try:
            cfg = self.vna.cal_config()
            if cfg is None:
                self._log("warn", "O VNA não informou a faixa da calibração "
                                  "(comando SENS1:CORR:DATA:PAR? indisponível).")
            else:
                self.config_read.emit(cfg, "cal")
        except InstrumentError as e:
            self.error.emit(str(e))

    def _require(self) -> bool:
        if self.vna is None:
            self.error.emit("VNA não conectado.")
            return False
        return True

    def _report_errors(self, context: str) -> list[str]:
        try:
            errs = self.vna.errors()
        except InstrumentError:
            return []
        for e in errs:
            self._log("warn", f"VNA ({context}): {e}")
        return errs

    # -------------------------------------------------------------- preparação
    def _prepare(self, s: AcquisitionSettings) -> tuple[np.ndarray, SweepConfig, float]:
        """Aplica (ou lê) o estímulo, prepara traços. Devolve (freq, cfg, sweep_time)."""
        if s.apply_to_instrument:
            actual, errs = self.vna.apply_config(s.sweep)
            for e in errs:
                self._log("warn", f"VNA recusou/ajustou um valor: {e}")
            if abs(actual.power_dbm - s.sweep.power_dbm) > 0.01:
                self._log("warn", f"Potência ajustada pelo VNA para {actual.power_dbm:g} dBm.")
            cfg = actual
            self.config_read.emit(cfg, "vna")
        else:
            cfg = self.vna.read_config()
            self.config_read.emit(cfg, "vna")
        freq = self.vna.prepare(s.params)
        self._report_errors("preparação")
        cal = self.vna.cal_info(cfg)
        self.cal_status.emit(cal)
        if cal.status in ("off", "interpolated"):
            self._log("warn", f"Calibração: {cal.detail}")
        return freq, cfg, self.vna.sweep_time_s()

    def _prepare_with_retries(self, s: AcquisitionSettings):
        for attempt in range(1, s.max_retries + 1):
            try:
                return self._prepare(s)
            except CommError as e:
                if attempt == s.max_retries or self._stop.is_set():
                    raise
                self._log("warn", f"Falha ao preparar o VNA (tentativa {attempt}): {e}")
                self.vna.clear()
                self._stop.wait(1.0)

    def _metadata(self, s: AcquisitionSettings, cfg: SweepConfig) -> dict:
        import pyvisa
        import PySide6

        return {
            "app": "ZVA40 Controller", "app_version": __version__,
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "instrument": self.state.to_dict() if self.state else {},
            "sweep_used": cfg.to_dict(),
            "settings": s.to_dict(),
            "calibration_at_start": self.vna.cal_info(cfg).to_dict(),
            "data_format": "SDAT (dados complexos corrigidos), gravados como dB e fase",
            "versions": {"python": platform.python_version(), "numpy": np.__version__,
                         "pyvisa": pyvisa.__version__, "pyside6": PySide6.__version__},
        }

    def _single_temperature(self, s: AcquisitionSettings) -> float | None:
        if s.temperature.source == "manual":
            return self.manual_temperature.read()
        if s.temperature.source == "serial" and self.temperature_monitor is not None:
            return self.temperature_monitor.current()
        return None

    def _features(self, s: AcquisitionSettings, r: SweepResult) -> None:
        for p, z in r.traces.items():
            kind = s.track_kinds.get(p, "min")
            r.features[p] = find_extremum(r.freq_hz, to_db(z), kind)

    # ------------------------------------------------------------- medição única
    @Slot(object)
    def measure_single(self, s: AcquisitionSettings) -> None:
        if not self._require():
            return
        self.busy.emit(True)
        try:
            freq, cfg, st = self._prepare(s)
            temp = self._single_temperature(s)
            traces = self.vna.measure(s.params, st)
            r = SweepResult(timestamp=datetime.now(), elapsed_s=0.0, freq_hz=freq,
                            traces=traces, temperature_c=temp,
                            cal_on=self.vna.correction_on(), label=s.label)
            self._features(s, r)
            r.features["_settings"] = cfg.to_dict()
            r.features["_cal"] = self.vna.cal_info(cfg).to_dict()
            self._report_errors("medição")
            self.vna.write("INIT1:CONT ON")  # tela do VNA volta a atualizar
            self.single_done.emit(r)
            self._log("info", f"Medição '{s.label}' concluída ({', '.join(s.params)}, "
                              f"{freq.size} pontos, calibração {'ligada' if r.cal_on else 'DESLIGADA'}).")
            for p in s.params:
                ex = r.features.get(p)
                if ex is not None:
                    kind = "máximo" if s.track_kinds.get(p) == "max" else "mínimo"
                    self._log("info", f"   {p}: {kind} em {ex.freq_hz / 1e9:.6f} GHz, "
                                      f"{ex.level_db:.3f} dB")
        except InstrumentError as e:
            self._log("error", f"Falha na medição: {e}")
            self.vna and self.vna.clear()
            self.error.emit(f"Falha na medição:\n{e}")
        finally:
            self.busy.emit(False)

    # --------------------------------------------------------- medição contínua
    @Slot(object)
    def run_continuous(self, s: AcquisitionSettings) -> None:
        if not self._require():
            return
        self._stop.clear()
        self.busy.emit(True)
        sensor = None
        temp_sink = None
        temp_missing = False
        n = 0
        folder = ""
        t0 = time.monotonic()
        self._t0_wall = datetime.now()
        try:
            freq, cfg, st = self._prepare_with_retries(s)
            self.writer = SessionWriter(s.out_dir, s.session_name, s.params, freq,
                                        self._metadata(s, cfg))
            folder = self.writer.folder
            try:
                sensor = open_source(s.temperature, self.manual_temperature,
                                     self.temperature_monitor)
            except Exception as e:
                self._log("warn", f"Termômetro indisponível ({e}). Seguindo sem temperatura.")
                sensor = open_source(TemperatureConfig(), self.manual_temperature)
            if s.temperature.source == "serial" and self.temperature_monitor is not None:
                temp_sink = self._start_temperature_log(t0)
            self.continuous_started.emit(folder)
            self._log("info", f"Sessão iniciada em {folder}")
            sched = AdaptiveScheduler(s.adaptive)
            next_due = time.monotonic()

            while not self._stop.is_set():
                self._wait_until(next_due, sched.mode)
                if self._stop.is_set():
                    break
                t_sweep = time.monotonic()
                try:
                    r, freq, st = self._acquire(s, freq, st, sensor, t0, n + 1)
                except CommError:
                    if self._stop.is_set():
                        break
                    try:
                        freq, st = self._recover(s, t0)
                    except CommError:
                        break  # usuário parou durante a reconexão
                    next_due = time.monotonic()
                    continue
                n += 1
                if s.temperature.source == "serial":
                    missing = r.temperature_c is None
                    if missing != temp_missing:
                        temp_missing = missing
                        self._log("warn" if missing else "info",
                                  "Sem leitura válida de temperatura do Arduino; os sweeps ficam "
                                  "sem temperatura até ela voltar." if missing
                                  else "Temperatura do Arduino voltou a chegar.")
                self._features(s, r)
                interval, entered = sched.update(r.features.get(s.track_param))
                r.mode = sched.mode
                if entered:
                    msg = f"Modo rápido ativado ({sched.last_reason})."
                    self._log("info", msg)
                    self.writer.write_event(datetime.now(), time.monotonic() - t0, msg)
                self.writer.write_sweep(r)
                self.sweep_done.emit(r)
                next_due = max(t_sweep + interval, time.monotonic())
                self.next_sweep.emit(time.time() + (next_due - time.monotonic()), sched.mode)
        except (InstrumentError, OSError) as e:
            self._log("error", f"Medição contínua interrompida: {e}")
            self.error.emit(f"Medição contínua interrompida:\n{e}")
        finally:
            self._drain_events(t0)
            if temp_sink is not None:
                self.temperature_monitor.remove_sink(temp_sink)
            if sensor is not None:
                sensor.close()
            if self.writer is not None:
                self._log("info", f"Sessão encerrada: {n} sweeps gravados.")
                self.writer.close(finished_at=datetime.now().isoformat(timespec="seconds"),
                                  sweeps=n)
                self.writer = None
            self.continuous_finished.emit(folder, n)
            self.busy.emit(False)

    def _start_temperature_log(self, t0: float):
        """Liga o temperature.csv: cada linha do Arduino vai para o arquivo, na hora."""
        writer = self.writer
        writer.open_temperature_log()
        last_state = {"status": "ok"}

        def sink(rd) -> None:
            writer.write_temperature(rd.wall, rd.mono - t0, rd.temperature_c, rd.setpoint_c,
                                     rd.pwm, rd.status, rd.raw)
            if rd.status != last_state["status"]:
                last_state["status"] = rd.status
                text = ("Arduino informou ERRO no sensor de temperatura: " + rd.raw
                        if rd.status == "sensor_error" else "Sensor de temperatura voltou a responder.")
                self.add_event(text)

        self.temperature_monitor.add_sink(sink)
        self._log("info", "Gravando todas as leituras de temperatura em temperature.csv.")
        return sink

    def _wait_until(self, due: float, mode: str = "") -> None:
        """Espera interrompível; grava eventos marcados enquanto espera."""
        while not self._stop.is_set():
            self._drain_events(None)
            left = due - time.monotonic()
            if left <= 0:
                return
            self._stop.wait(min(left, 0.2))

    def _drain_events(self, t0: float | None) -> None:
        while True:
            try:
                when, text = self._events.get_nowait()
            except queue.Empty:
                return
            if self.writer:
                elapsed = (when - self._t0_wall).total_seconds() if self._t0_wall else 0.0
                self.writer.write_event(when, elapsed, text)
            self._log("info", f"Evento: {text}")

    def _acquire(self, s, freq, st, sensor, t0, index):
        """Um sweep completo, com novas tentativas em falha de comunicação."""
        last = None
        for attempt in range(1, s.max_retries + 1):
            try:
                temp = sensor.read() if sensor else None
                ts = datetime.now()
                traces = self.vna.measure(s.params, st)
                cal_on = self.vna.correction_on()
                new_freq = self.vna.stimulus()
                if new_freq.shape != freq.shape or not np.allclose(new_freq, freq):
                    msg = "O eixo de frequência mudou no VNA; continuando em novos arquivos."
                    self._log("warn", msg)
                    self.writer.rollover(new_freq)
                    self.writer.write_event(ts, time.monotonic() - t0, msg)
                    freq = new_freq
                    st = self.vna.sweep_time_s()
                if attempt > 1:
                    self.comm_state.emit("ok")
                r = SweepResult(timestamp=ts, elapsed_s=time.monotonic() - t0, freq_hz=freq,
                                traces=traces, sweep_index=index, temperature_c=temp,
                                cal_on=cal_on)
                if cal_on is False:
                    self._log("warn", "A correção (calibração) está DESLIGADA neste sweep.")
                return r, freq, st
            except CommError as e:
                last = e
                self.comm_state.emit("retrying")
                self._log("warn", f"Falha de comunicação (tentativa {attempt}/{s.max_retries}): {e}")
                self.vna.clear()
                if self._stop.wait(1.0 * attempt):
                    break
        raise last if last else CommError("interrompido")

    def _recover(self, s: AcquisitionSettings, t0: float):
        """Reconecta até conseguir (ou até o usuário parar). Não perde a sessão."""
        self.comm_state.emit("lost")
        msg = "Comunicação perdida; tentando reconectar."
        self._log("error", msg)
        self.writer.write_event(datetime.now(), time.monotonic() - t0, msg)
        delay = 2.0
        while not self._stop.is_set():
            try:
                self._open(self.address, getattr(self, "binary", False))
                freq, _cfg, st = self._prepare(s)
                if freq.shape != self.writer.freq_hz.shape or not np.allclose(freq, self.writer.freq_hz):
                    self.writer.rollover(freq)
                self.comm_state.emit("ok")
                msg = "Reconectado; medição retomada."
                self._log("info", msg)
                self.writer.write_event(datetime.now(), time.monotonic() - t0, msg)
                return freq, st
            except (InstrumentError, OSError) as e:
                self._log("warn", f"Reconexão falhou ({e}); nova tentativa em {delay:.0f} s.")
                if self._stop.wait(delay):
                    break
                delay = min(delay * 2, 60.0)
        raise CommError("parado pelo usuário durante a reconexão")
