"""Leitura contínua da temperatura enviada por um Arduino (ou termômetro) pela USB.

O Arduino do controle de temperatura envia, cerca de 1 vez por segundo, linhas como
    Meta: -20.00 C | Atual: 3.94 C | PWM Aplicado: 128.00
e, quando o sensor falha,
    Erro na leitura do sensor. Desligando Peltier.

O monitor roda numa thread própria, independente do VNA: lê todas as linhas, guarda a
leitura mais recente e entrega cada uma a quem estiver interessado (gráfico ao vivo e
arquivo temperature.csv da sessão). Se o cabo cair, tenta reabrir a porta sozinho.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

log = logging.getLogger(__name__)

_NUM = r"([-+]?\d+(?:[.,]\d+)?)"
_TEMP = re.compile(r"\b(?:atual|current|temp(?:eratura|erature)?|t)\s*[:=]\s*" + _NUM, re.I)
_SETPOINT = re.compile(r"\b(?:meta|setpoint|alvo|sp)\s*[:=]\s*" + _NUM, re.I)
_PWM = re.compile(r"\bpwm[^:=\d-]*[:=]\s*" + _NUM, re.I)
_ONLY_NUMBER = re.compile(r"^\s*" + _NUM + r"\s*(?:°?\s*C)?\s*$", re.I)
_ERROR = re.compile(r"erro|error|disconnected|desconectad", re.I)

# O DS18B20 devolve -127 °C (DEVICE_DISCONNECTED_C) quando não responde,
# e 85 °C quando a conversão não terminou (valor de reset).
_INVALID_TEMPS = (-127.0, 85.0)


def _f(m) -> float | None:
    return float(m.group(1).replace(",", ".")) if m else None


@dataclass
class Reading:
    """Uma linha recebida da porta serial."""

    wall: datetime                     # hora do PC em que a linha chegou
    mono: float                        # time.monotonic() no mesmo instante
    temperature_c: float | None = None
    setpoint_c: float | None = None
    pwm: float | None = None
    status: str = "ok"                 # 'ok' | 'sensor_error'
    raw: str = ""


def parse_line(line: str, wall: datetime | None = None, mono: float | None = None) -> Reading | None:
    """Interpreta uma linha. Devolve None se a linha não tiver nada útil.

    Aceita o formato do Arduino ('Meta: ... | Atual: ... | PWM ...') e também
    termômetros que enviam só o número ('23.5' ou '23.5 C').
    """
    text = (line or "").strip()
    if not text:
        return None
    r = Reading(wall=wall or datetime.now(), mono=time.monotonic() if mono is None else mono,
                raw=text)
    r.temperature_c = _f(_TEMP.search(text))
    r.setpoint_c = _f(_SETPOINT.search(text))
    r.pwm = _f(_PWM.search(text))
    if r.temperature_c is None and r.setpoint_c is None and r.pwm is None:
        r.temperature_c = _f(_ONLY_NUMBER.match(text))
    if _ERROR.search(text):
        r.status = "sensor_error"
        r.temperature_c = None
    elif r.temperature_c is not None and r.temperature_c in _INVALID_TEMPS:
        r.status = "sensor_error"
        r.temperature_c = None
    if r.status == "ok" and r.temperature_c is None and r.setpoint_c is None and r.pwm is None:
        return None
    return r


@dataclass
class MonitorStats:
    lines: int = 0
    readings: int = 0
    sensor_errors: int = 0
    reconnects: int = 0
    started: float = field(default_factory=time.monotonic)


class SerialTemperatureMonitor:
    """Lê a porta serial continuamente numa thread.

    `on_reading(reading)` e `on_state(state, message)` são chamados a partir da thread
    de leitura; quem os usa na interface deve repassar por sinal Qt.
    Estados: 'connecting', 'ok', 'no_data', 'sensor_error', 'lost', 'closed'.
    """

    STALE_S = 10.0  # sem leitura válida há mais que isso = temperatura desconhecida

    def __init__(self, on_reading: Callable[[Reading], None] | None = None,
                 on_state: Callable[[str, str], None] | None = None,
                 serial_factory: Callable[..., object] | None = None):
        self.on_reading = on_reading
        self.on_state = on_state
        self._serial_factory = serial_factory or _open_serial
        self._lock = threading.Lock()
        self._sinks: list[Callable[[Reading], None]] = []
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._latest: Reading | None = None        # última linha (válida ou erro)
        self._latest_temp: Reading | None = None   # última com temperatura válida
        self.port = ""
        self.baudrate = 9600
        self.state = "closed"
        self.stats = MonitorStats()

    # ------------------------------------------------------------------ controle
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, port: str, baudrate: int = 9600) -> None:
        self.stop()
        self.port, self.baudrate = port, int(baudrate)
        self._stop.clear()
        with self._lock:
            self._latest = self._latest_temp = None
        self.stats = MonitorStats()
        self._thread = threading.Thread(target=self._run, name="serial-temperature", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        self._thread = None
        if self.state != "closed":
            self._set_state("closed", "")

    # ------------------------------------------------------------------ leitura
    def current(self, max_age_s: float | None = None) -> float | None:
        """Temperatura mais recente, ou None se não houver leitura válida recente."""
        age = self.STALE_S if max_age_s is None else max_age_s
        with self._lock:
            r, last = self._latest_temp, self._latest
        if r is None or time.monotonic() - r.mono > age:
            return None
        if last is not None and last.status == "sensor_error" and last.mono > r.mono:
            return None
        return r.temperature_c

    def latest(self) -> Reading | None:
        with self._lock:
            return self._latest

    def add_sink(self, fn: Callable[[Reading], None]) -> None:
        with self._lock:
            self._sinks.append(fn)

    def remove_sink(self, fn: Callable[[Reading], None]) -> None:
        with self._lock:
            if fn in self._sinks:
                self._sinks.remove(fn)

    # ------------------------------------------------------------------ thread
    def _set_state(self, state: str, message: str) -> None:
        if state == self.state:
            return
        self.state = state
        log.info("Temperatura (serial %s): %s %s", self.port, state, message)
        if self.on_state:
            try:
                self.on_state(state, message)
            except Exception:  # pragma: no cover - nunca derrubar a thread pela interface
                log.exception("on_state")

    def _run(self) -> None:
        delay = 2.0
        first = True
        while not self._stop.is_set():
            self._set_state("connecting", f"Abrindo {self.port} ({self.baudrate} baud)…")
            try:
                ser = self._serial_factory(self.port, self.baudrate)
            except Exception as e:
                self._set_state("lost", f"Não foi possível abrir {self.port}: {e}")
                if self._stop.wait(delay):
                    break
                delay = min(delay * 2, 30.0)
                continue
            if not first:
                self.stats.reconnects += 1
            first = False
            delay = 2.0
            try:
                self._read_loop(ser)
            except Exception as e:
                if not self._stop.is_set():
                    self._set_state("lost", f"A porta {self.port} parou de responder: {e}")
            finally:
                try:
                    ser.close()
                except Exception:
                    pass
            if self._stop.wait(delay):
                break

    def _read_loop(self, ser) -> None:
        buf = b""
        skip_first = True   # a primeira linha pode chegar cortada ao meio
        last_line = time.monotonic()
        while not self._stop.is_set():
            chunk = ser.read(256)  # retorna após o timeout mesmo sem dados
            now = time.monotonic()
            if chunk:
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    last_line = now
                    if skip_first:
                        skip_first = False
                        continue
                    self._handle(raw.decode("utf-8", errors="replace"))
                if len(buf) > 4096:  # lixo sem fim de linha (baud errado?)
                    buf = b""
            if now - last_line > self.STALE_S:
                self._set_state("no_data", f"Nenhuma linha recebida há mais de {self.STALE_S:.0f} s "
                                           "(confira a porta, o baud e se o Arduino está ligado).")

    def _handle(self, line: str) -> None:
        self.stats.lines += 1
        r = parse_line(line)
        if r is None:
            return
        with self._lock:
            self._latest = r
            if r.temperature_c is not None:
                self._latest_temp = r
            sinks = list(self._sinks)
        if r.status == "sensor_error":
            self.stats.sensor_errors += 1
            self._set_state("sensor_error", f"O Arduino informou erro no sensor: {r.raw}")
        elif r.temperature_c is not None:
            self.stats.readings += 1
            self._set_state("ok", "")
        for fn in sinks:
            try:
                fn(r)
            except Exception:
                log.exception("sink de temperatura")
        if self.on_reading:
            try:
                self.on_reading(r)
            except Exception:  # pragma: no cover
                log.exception("on_reading")


SIM_PORT = "SIM"


class SimulatedArduino:
    """Imita a porta serial do Arduino do controle de temperatura (para treinar e testar).

    Envia o mesmo formato do programa_final.ino. A temperatura cai de `start_c` em direção
    à meta com constante de tempo `tau_s`. `fail_sensor_after` (linhas) simula o sensor
    solto; `drop_after` (linhas) simula o cabo USB sendo puxado (read() levanta erro).
    """

    def __init__(self, period_s: float = 1.0, start_c: float = 20.0, setpoint_c: float = -20.0,
                 tau_s: float = 600.0, fail_sensor_after: int | None = None,
                 sensor_error_lines: int = 3, drop_after: int | None = None):
        self.period_s = period_s
        self.temp = start_c
        self.setpoint = setpoint_c
        self.tau_s = tau_s
        self.fail_sensor_after = fail_sensor_after
        self.sensor_error_lines = sensor_error_lines
        self.drop_after = drop_after
        self.sent = 0
        self.timeout = 0.5
        self._next = time.monotonic()
        self._pending = b"o: 3 C | PWM Aplicado: 1"  # pedaço de linha, como ao abrir a porta no meio

    def _line(self) -> bytes:
        self.sent += 1
        self.temp += (self.setpoint - self.temp) * (1 - pow(2.718281828, -self.period_s / self.tau_s))
        f = self.fail_sensor_after
        if f is not None and f < self.sent <= f + self.sensor_error_lines:
            return b"Erro na leitura do sensor. Desligando Peltier.\r\n"
        pwm = max(0.0, min(255.0, 12.0 * (self.temp - self.setpoint)))
        return (f"Meta: {self.setpoint:.2f} C | Atual: {self.temp:.2f} C | "
                f"PWM Aplicado: {pwm:.2f}\r\n").encode()

    def read(self, n: int = 1) -> bytes:
        if self.drop_after is not None and self.sent >= self.drop_after:
            raise OSError("dispositivo USB removido (simulado)")
        if self._pending:
            out, self._pending = self._pending, b""
            return out
        wait = self._next - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, self.timeout))
            if self._next - time.monotonic() > 0:
                return b""
        self._next = max(self._next + self.period_s, time.monotonic())
        return self._line()

    def close(self) -> None:
        pass


def _open_serial(port: str, baudrate: int):
    """Abre a porta sem pulsar o DTR, para não reiniciar o Arduino (e o PID dele)."""
    if port.strip().upper() == SIM_PORT:
        return SimulatedArduino()
    import serial  # pyserial

    s = serial.Serial()
    s.port = port
    s.baudrate = baudrate
    s.timeout = 0.5
    s.dtr = False
    s.rts = False
    s.open()
    return s
