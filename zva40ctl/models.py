"""Estruturas de dados compartilhadas entre driver, aquisição, gravação e interface."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime

import numpy as np

VALID_PARAMS = ("S11", "S21", "S12", "S22")


@dataclass
class SweepConfig:
    """Estímulo do canal 1 do VNA."""

    start_hz: float = 1e9
    stop_hz: float = 4e9
    points: int = 1001
    power_dbm: float = 0.0
    ifbw_hz: float = 10e3

    def validate(self) -> list[str]:
        """Retorna a lista de problemas (vazia se estiver tudo certo)."""
        problems = []
        if self.start_hz >= self.stop_hz:
            problems.append("start>=stop")
        if not (10e6 <= self.start_hz <= 40e9) or not (10e6 <= self.stop_hz <= 40e9):
            problems.append("freq_range")
        if not (2 <= self.points <= 60001):
            problems.append("points")
        if self.ifbw_hz <= 0:
            problems.append("ifbw")
        return problems

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CalInfo:
    """Estado da correção de erros (calibração) do canal 1.

    status: 'ok' | 'interpolated' | 'off' | 'on_unverified' | 'unknown'
    """

    status: str = "unknown"
    enabled: bool | None = None
    cal_start_hz: float | None = None
    cal_stop_hz: float | None = None
    cal_points: int | None = None
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class InstrumentState:
    """Informações lidas do instrumento que vão para os metadados."""

    idn: str = ""
    address: str = ""
    averaging_on: bool | None = None
    averaging_count: int | None = None
    simulated: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SweepResult:
    """Um sweep completo, com os dados complexos de cada parâmetro."""

    timestamp: datetime
    elapsed_s: float
    freq_hz: np.ndarray
    traces: dict[str, np.ndarray]  # parâmetro -> array complexo
    sweep_index: int = 0
    temperature_c: float | None = None
    cal_on: bool | None = None
    label: str = ""
    features: dict = field(default_factory=dict)
    mode: str = ""


def to_db(z: np.ndarray) -> np.ndarray:
    return 20.0 * np.log10(np.abs(z) + 1e-15)


def to_phase_deg(z: np.ndarray) -> np.ndarray:
    return np.degrees(np.angle(z))
