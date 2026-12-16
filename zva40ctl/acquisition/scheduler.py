"""Agendador adaptativo: mede mais rápido quando o sensor muda depressa."""

from __future__ import annotations

from dataclasses import dataclass, asdict

from .features import Extremum


@dataclass
class AdaptiveConfig:
    enabled: bool = True
    normal_interval_s: float = 60.0
    fast_interval_s: float = 10.0
    delta_freq_hz: float = 2e6       # variação da ressonância entre sweeps
    delta_level_db: float = 1.0      # variação do nível na ressonância entre sweeps
    calm_sweeps: int = 6             # sweeps calmos seguidos para voltar ao normal

    def to_dict(self) -> dict:
        return asdict(self)


class AdaptiveScheduler:
    """Decide o intervalo até o próximo sweep.

    Entra em modo rápido quando a ressonância anda mais que delta_freq_hz ou o
    nível muda mais que delta_level_db entre dois sweeps seguidos. Volta ao modo
    normal depois de calm_sweeps sweeps seguidos abaixo dos dois limites.
    """

    NORMAL = "normal"
    FAST = "fast"

    def __init__(self, cfg: AdaptiveConfig):
        self.cfg = cfg
        self.mode = self.NORMAL
        self.last: Extremum | None = None
        self.calm = 0
        self.last_reason = ""

    def reset(self) -> None:
        self.mode = self.NORMAL
        self.last = None
        self.calm = 0

    def interval(self) -> float:
        if self.cfg.enabled and self.mode == self.FAST:
            return self.cfg.fast_interval_s
        return self.cfg.normal_interval_s

    def update(self, feature: Extremum | None) -> tuple[float, bool]:
        """Recebe o indicador do sweep atual. Devolve (intervalo, entrou_no_rapido)."""
        entered = False
        self.last_reason = ""
        if not self.cfg.enabled or feature is None:
            if feature is not None:
                self.last = feature
            return self.interval(), False
        if self.last is not None:
            df = abs(feature.freq_hz - self.last.freq_hz)
            dl = abs(feature.level_db - self.last.level_db)
            if df >= self.cfg.delta_freq_hz or dl >= self.cfg.delta_level_db:
                self.last_reason = f"Δf={df / 1e6:.3f} MHz, Δnível={dl:.2f} dB"
                entered = self.mode != self.FAST
                self.mode = self.FAST
                self.calm = 0
            elif self.mode == self.FAST:
                self.calm += 1
                if self.calm >= self.cfg.calm_sweeps:
                    self.mode = self.NORMAL
                    self.calm = 0
        self.last = feature
        return self.interval(), entered
