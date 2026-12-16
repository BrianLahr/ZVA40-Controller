"""Fontes de temperatura gravadas junto com cada sweep."""

from __future__ import annotations

import threading
from dataclasses import dataclass, asdict



@dataclass
class TemperatureConfig:
    source: str = "none"  # 'none' | 'manual' | 'serial'
    serial_port: str = ""
    baudrate: int = 9600

    def to_dict(self) -> dict:
        return asdict(self)


def parse_temperature(line: str) -> float | None:
    """Temperatura de uma linha de texto (entende o formato do Arduino 'Atual: x')."""
    from .serial_monitor import parse_line

    r = parse_line(line)
    return r.temperature_c if r else None


class ManualTemperature:
    """Valor digitado na interface. Pode ser atualizado durante a medição."""

    def __init__(self, value: float | None = None):
        self._lock = threading.Lock()
        self._value = value

    def set(self, value: float | None) -> None:
        with self._lock:
            self._value = value

    def read(self) -> float | None:
        with self._lock:
            return self._value

    def close(self) -> None:
        pass


class SerialSource:
    """Temperatura vinda do monitor serial contínuo (Arduino ou termômetro USB).

    O monitor pertence à interface e fica aberto entre sessões; esta classe só
    consulta a leitura mais recente.
    """

    def __init__(self, monitor):
        self.monitor = monitor

    def read(self) -> float | None:
        return self.monitor.current()

    def close(self) -> None:
        pass


class NoTemperature:
    def read(self):
        return None

    def close(self):
        pass


def open_source(cfg: TemperatureConfig, manual: ManualTemperature, monitor=None):
    if cfg.source == "manual":
        return manual
    if cfg.source == "serial":
        if monitor is None or not monitor.running:
            raise RuntimeError("a porta serial da temperatura não está conectada")
        return SerialSource(monitor)
    return NoTemperature()


# Chips USB-serial usados em Arduinos (oficiais e compatíveis)
_ARDUINO_VIDS = {0x2341, 0x2A03, 0x1B4F, 0x239A, 0x1A86, 0x0403, 0x10C4}


@dataclass
class SerialPortInfo:
    device: str          # 'COM3'
    description: str     # 'USB-SERIAL CH340'
    arduino_like: bool

    @property
    def label(self) -> str:
        return f"{self.device} · {self.description}" if self.description else self.device


def serial_ports() -> list[SerialPortInfo]:
    """Portas COM presentes, com o nome do dispositivo; as que parecem Arduino primeiro."""
    try:
        from serial.tools import list_ports

        found = list_ports.comports()
    except Exception:
        return []
    out = []
    for p in found:
        desc = (p.description or "").replace(f"({p.device})", "").strip()
        if desc in ("n/a", p.device):
            desc = ""
        arduino = (p.vid in _ARDUINO_VIDS) or "arduino" in desc.lower()
        out.append(SerialPortInfo(p.device, desc, arduino))
    return sorted(out, key=lambda i: (not i.arduino_like, i.device))


def port_from_label(text: str) -> str:
    """'COM3 · USB-SERIAL CH340' -> 'COM3' (aceita também o nome digitado à mão)."""
    return (text or "").split(" · ")[0].strip()


def list_serial_ports() -> list[str]:
    return [p.device for p in serial_ports()]
