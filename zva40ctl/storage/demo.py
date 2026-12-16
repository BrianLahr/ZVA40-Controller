"""Gera uma sessão de exemplo (sintética) no mesmo formato de uma medição real.

Serve para testar o visualizador sem o VNA e para medir desempenho com sessões
grandes. A "física" é só ilustrativa: um ressonador cuja frequência acompanha a
temperatura e salta quando a água congela, com o modo rápido ligado durante as
transições, como faria o intervalo adaptativo.

    python -m zva40ctl.storage.demo C:\\saida --minutes 60 --points 4001
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta

import numpy as np

from .. import __version__
from ..acquisition.features import find_extremum
from ..models import SweepResult, to_db
from .writer import SessionWriter


def _temperature(t_s: float, total_s: float) -> float:
    """20 °C -> 0 °C (resfria), patamar de congelamento, depois até -12 °C."""
    a, b = 0.30 * total_s, 0.55 * total_s
    if t_s < a:
        return 20.0 - 20.0 * (t_s / a)
    if t_s < b:
        return 0.0 + 0.15 * np.sin(t_s / 40.0)
    return -12.0 * (1 - np.exp(-(t_s - b) / (0.15 * total_s)))


def _ice_fraction(t_s: float, total_s: float) -> float:
    """Congelamento rápido (~3 min) logo após chegar a 0 °C."""
    a = 0.30 * total_s + 90.0
    return float(1.0 / (1.0 + np.exp(-(t_s - a) / 35.0)))


def _crack(t_s: float, total_s: float) -> float:
    """Pequeno salto mais tarde (rachadura/acomodação do gelo)."""
    a = 0.80 * total_s
    return float(1.0 / (1.0 + np.exp(-(t_s - a) / 20.0)))


def _traces(freq: np.ndarray, f0: float, q: float, depth: float, rng) -> dict[str, np.ndarray]:
    x = 2j * q * (freq - f0) / f0
    lor = 1.0 / (1.0 + x)
    s21 = (1.0 - depth * lor) * 0.85 * np.exp(-1j * 2 * np.pi * freq * 2.1e-9)
    s11 = (0.25 + 0.55 * lor) * np.exp(-1j * 2 * np.pi * freq * 1.3e-9)
    noise = 10 ** (-55 / 20)
    for z in (s21, s11):
        z += noise * (rng.standard_normal(freq.size) + 1j * rng.standard_normal(freq.size))
    return {"S11": s11, "S21": s21}


def make_demo_session(base_dir: str, minutes: float = 60.0, normal_s: float = 15.0,
                      fast_s: float = 5.0, points: int = 4001, start_hz: float = 1e9,
                      stop_hz: float = 5e9, name: str = "exemplo gelo",
                      finished: bool = True, temperature_log: bool = True,
                      start: datetime | None = None, seed: int = 1) -> str:
    """Grava a sessão e devolve a pasta."""
    rng = np.random.default_rng(seed)
    total = minutes * 60.0
    freq = np.linspace(start_hz, stop_hz, points)
    t0 = start or datetime.now().replace(microsecond=0) - timedelta(seconds=total)
    meta = {
        "app": "ZVA40 Controller", "app_version": __version__,
        "started_at": t0.isoformat(timespec="seconds"),
        "instrument": {"idn": "Rohde-Schwarz,ZVA40-4Port,0,0 (SESSÃO DE EXEMPLO)",
                       "address": "DEMO", "simulated": True},
        "sweep_used": {"start_hz": start_hz, "stop_hz": stop_hz, "points": points,
                       "power_dbm": 0.0, "ifbw_hz": 5000.0},
        "settings": {"params": ["S11", "S21"], "session_name": name, "notes": "",
                     "label": "demo",
                     "adaptive": {"enabled": True, "normal_interval_s": normal_s,
                                  "fast_interval_s": fast_s, "delta_freq_hz": 2e6,
                                  "delta_level_db": 1.0, "calm_sweeps": 3},
                     "track_param": "S21", "track_kinds": {"S11": "max", "S21": "min"},
                     "temperature": {"source": "serial" if temperature_log else "manual",
                                     "serial_port": "COM3", "baudrate": 9600}},
        "calibration_at_start": {"status": "ok", "enabled": True, "cal_start_hz": start_hz,
                                 "cal_stop_hz": stop_hz, "cal_points": points,
                                 "detail": "Calibração ativa e compatível."},
        "data_format": "SDAT (dados complexos corrigidos), gravados como dB e fase",
    }
    w = SessionWriter(base_dir, name, ("S11", "S21"), freq, meta)
    if temperature_log:
        w.open_temperature_log()
        for s in range(int(total) + 1):
            tc = _temperature(s, total) + rng.normal(0, 0.03)
            status, temp = "ok", tc
            if 0.70 * total < s < 0.70 * total + 4:  # sensor falhou por alguns segundos
                status, temp = "sensor_error", None
            w.write_temperature(t0 + timedelta(seconds=s), float(s), temp, -20.0, 255.0, status,
                                "Erro na leitura do sensor." if temp is None else
                                f"Meta: -20.00 C | Atual: {tc:.2f} C | PWM Aplicado: 255.00")

    t, k, prev_f, calm, fast = 0.0, 1, None, 0, False
    events_at = {0.30: "água chegou a 0 °C", 0.55: "gelo formado", 0.80: "salto (rachadura?)"}
    while t <= total:
        temp = _temperature(t, total)
        ice = _ice_fraction(t, total)
        f0 = 2.45e9 + 1.0e6 * temp + 8.0e7 * ice + 1.5e7 * _crack(t, total)
        q = 180 + 220 * ice
        traces = _traces(freq, f0, q, 0.92 - 0.25 * ice, rng)
        feats = {p: find_extremum(freq, to_db(z), "min" if p == "S21" else "max")
                 for p, z in traces.items()}
        r = SweepResult(timestamp=t0 + timedelta(seconds=t), elapsed_s=t, freq_hz=freq,
                        traces=traces, sweep_index=k, temperature_c=round(temp, 2),
                        cal_on=True, features=feats, mode="fast" if fast else "normal")
        w.write_sweep(r)
        for frac, text in list(events_at.items()):
            if t >= frac * total:
                w.write_event(t0 + timedelta(seconds=t), t, text)
                del events_at[frac]
        # intervalo adaptativo simplificado
        fr = feats["S21"].freq_hz
        if prev_f is not None and abs(fr - prev_f) > 2e6:
            fast, calm = True, 0
        elif fast:
            calm += 1
            if calm >= 3:
                fast = False
        prev_f = fr
        t += fast_s if fast else normal_s
        k += 1
    if finished:
        w.close(finished_at=(t0 + timedelta(seconds=total)).isoformat(timespec="seconds"),
                sweeps=k - 1)
    else:
        w.close()
    return w.folder


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir")
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--points", type=int, default=4001)
    ap.add_argument("--normal", type=float, default=15)
    ap.add_argument("--fast", type=float, default=5)
    a = ap.parse_args()
    print(make_demo_session(a.out_dir, a.minutes, a.normal, a.fast, a.points))


if __name__ == "__main__":
    main()
