"""Extração de indicadores do sensor a partir de um sweep."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Extremum:
    freq_hz: float
    level_db: float


def find_extremum(freq_hz: np.ndarray, level_db: np.ndarray, kind: str = "min",
                  fmin_hz: float | None = None, fmax_hz: float | None = None
                  ) -> Extremum | None:
    """Mínimo (ou máximo) da curva, refinado por interpolação parabólica.

    A interpolação dá resolução melhor que o passo de frequência, o que deixa a
    frequência de ressonância muito menos "degrau" quando ela anda devagar.
    """
    f = np.asarray(freq_hz, dtype=float)
    y = np.asarray(level_db, dtype=float)
    if f.size == 0 or f.size != y.size:
        return None
    mask = np.ones(f.size, dtype=bool)
    if fmin_hz is not None:
        mask &= f >= fmin_hz
    if fmax_hz is not None:
        mask &= f <= fmax_hz
    idx_all = np.flatnonzero(mask & np.isfinite(y))
    if idx_all.size == 0:
        return None
    sub = y[idx_all]
    k = int(np.argmin(sub) if kind == "min" else np.argmax(sub))
    i = int(idx_all[k])
    if 0 < i < f.size - 1 and mask[i - 1] and mask[i + 1]:
        y0, y1, y2 = y[i - 1], y[i], y[i + 1]
        den = y0 - 2 * y1 + y2
        if den != 0:
            d = 0.5 * (y0 - y2) / den
            if -1 < d < 1:
                step = f[i + 1] - f[i] if d > 0 else f[i] - f[i - 1]
                return Extremum(freq_hz=float(f[i] + d * step),
                                level_db=float(y1 - 0.25 * (y0 - y2) * d))
    return Extremum(freq_hz=float(f[i]), level_db=float(y[i]))
