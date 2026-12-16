"""Leitura de uma pasta de sessão gravada pelo SessionWriter.

Usado pelo visualizador de sessões. Não depende do Qt: dá para usar também num
script ou notebook:

    from zva40ctl.storage.reader import load_session
    s = load_session(r"C:\\dados\\20261216_140000_gelo")
    f, y = s.curve(10, "S21")            # 11º sweep, |S21| em dB
    s.features["S21"].freq_hz           # ressonância de cada sweep

Tolera sessões em andamento ou interrompidas (última linha cortada, sem
"finished_at"), sessões divididas em *_part2.csv (eixo de frequência mudou) e
sessões sem features.csv ou sem temperature.csv.
"""

from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

import numpy as np

ProgressFn = Callable[[float, str], None]  # (0..1, texto); pode levantar exceção p/ cancelar

_DATA_RE = re.compile(r"^(S\d\d)_(dB|phase_deg)(?:_part(\d+))?\.csv$", re.IGNORECASE)


class SessionError(Exception):
    pass


def _ts(text: str) -> float:
    try:
        return datetime.fromisoformat(text.strip()).timestamp()
    except Exception:
        return float("nan")


def _num(text: str) -> float:
    try:
        return float(text) if text not in ("", None) else float("nan")
    except ValueError:
        return float("nan")


@dataclass
class Part:
    """Um trecho com o mesmo eixo de frequência (arquivos S21_dB.csv, S21_dB_part2.csv...)."""
    number: int
    freq_hz: np.ndarray
    db: dict[str, np.ndarray] = field(default_factory=dict)      # param -> (linhas, pontos)
    phase: dict[str, np.ndarray] = field(default_factory=dict)
    keys: dict[str, list[str]] = field(default_factory=dict)     # param -> timestamp de cada linha
    times: np.ndarray = field(default_factory=lambda: np.empty(0))  # do 1º parâmetro lido


@dataclass
class Features:
    freq_hz: np.ndarray
    level_db: np.ndarray


@dataclass
class TemperatureLog:
    t: np.ndarray
    temperature_c: np.ndarray
    setpoint_c: np.ndarray
    pwm: np.ndarray
    status: list[str]

    @property
    def sensor_errors(self) -> int:
        return sum(1 for s in self.status if s and s != "ok")


@dataclass
class Session:
    folder: str
    metadata: dict
    params: list[str]
    t: np.ndarray                 # instante de cada sweep (epoch, horário local)
    elapsed_s: np.ndarray
    sweep_no: np.ndarray
    mode: list[str]               # "normal" / "fast" por sweep
    temperature_c: np.ndarray     # temperatura atribuída a cada sweep
    cal_on: list[str]
    features: dict[str, Features]
    parts: list[Part]
    locate: list[dict[str, tuple[int, int]]]  # sweep -> param -> (índice da parte, linha)
    temperature_log: TemperatureLog | None
    events: list[tuple[float, float, str]]    # (t, elapsed_s, texto)
    log_text: str
    size_bytes: int
    truncated_rows: int = 0

    # ----------------------------------------------------------------- consultas
    @property
    def n(self) -> int:
        return int(self.t.size)

    @property
    def name(self) -> str:
        return os.path.basename(os.path.normpath(self.folder))

    @property
    def finished(self) -> bool:
        return bool(self.metadata.get("finished_at"))

    def is_fast(self, i: int) -> bool:
        return self.mode[i] == "fast"

    def part_of(self, i: int, param: str | None = None) -> int | None:
        loc = self.locate[i]
        if param is not None:
            hit = loc.get(param)
            return hit[0] if hit else None
        return next(iter(loc.values()))[0] if loc else None

    def curve(self, i: int, param: str, phase: bool = False):
        """(freq_hz, valores) do sweep i, ou None se o parâmetro não foi gravado nele."""
        hit = self.locate[i].get(param)
        if hit is None:
            return None
        part = self.parts[hit[0]]
        mats = part.phase if phase else part.db
        if param not in mats:
            return None
        return part.freq_hz, mats[param][hit[1]]

    def fast_segments(self) -> list[tuple[int, int]]:
        """Trechos contínuos em modo rápido, como (primeiro, último) índice de sweep."""
        segs, start = [], None
        for i, m in enumerate(self.mode):
            if m == "fast" and start is None:
                start = i
            elif m != "fast" and start is not None:
                segs.append((start, i - 1))
                start = None
        if start is not None:
            segs.append((start, self.n - 1))
        return segs

    def nearest(self, when: float) -> int:
        if self.n == 0:
            return 0
        i = int(np.searchsorted(self.t, when))
        if i <= 0:
            return 0
        if i >= self.n:
            return self.n - 1
        return i if abs(self.t[i] - when) < abs(when - self.t[i - 1]) else i - 1

    def value_range(self, params, phase: bool = False) -> tuple[float, float] | None:
        lo, hi = np.inf, -np.inf
        for part in self.parts:
            mats = part.phase if phase else part.db
            for p in params:
                m = mats.get(p)
                if m is None or m.size == 0:
                    continue
                finite = m[np.isfinite(m)]
                if finite.size:
                    lo, hi = min(lo, float(finite.min())), max(hi, float(finite.max()))
        return (lo, hi) if np.isfinite(lo) else None

    def sweep_csv(self, i: int, path: str) -> None:
        """Grava um sweep: frequência e, para cada parâmetro, dB e fase."""
        cols, header, freq = [], ["frequency_Hz"], None
        for p in self.params:
            for phase, suffix in ((False, "dB"), (True, "deg")):
                c = self.curve(i, p, phase)
                if c is not None:
                    freq = c[0] if freq is None else freq
                    header.append(f"{p}_{suffix}")
                    cols.append(c[1])
        if freq is None:
            raise SessionError("Este sweep não tem curvas gravadas.")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([f"# {self.name}", f"sweep {int(self.sweep_no[i])}",
                        datetime.fromtimestamp(self.t[i]).isoformat(timespec="milliseconds"),
                        f"T={self.temperature_c[i]:.3f} C" if np.isfinite(self.temperature_c[i]) else "T=",
                        f"mode={self.mode[i]}"])
            w.writerow(header)
            for k, fr in enumerate(freq):
                w.writerow([f"{fr:.12g}"] + [f"{col[k]:.6f}" for col in cols])


# --------------------------------------------------------------------- leitura
def is_session_folder(folder: str) -> bool:
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    return "features.csv" in names or any(_DATA_RE.match(n) for n in names)


def list_sessions(base_dir: str) -> list[str]:
    """Subpastas de base_dir que são sessões, da mais recente para a mais antiga."""
    try:
        entries = [os.path.join(base_dir, d) for d in os.listdir(base_dir)]
    except OSError:
        return []
    found = [d for d in entries if os.path.isdir(d) and is_session_folder(d)]
    return sorted(found, key=lambda d: os.path.basename(d), reverse=True)


def _read_matrix(path: str, progress: Callable[[int], None] | None):
    """Arquivo de curvas: (eixo de frequência, timestamps, matriz float32, linhas cortadas)."""
    keys: list[str] = []
    rows: list[np.ndarray] = []
    cut = 0
    with open(path, "r", encoding="utf-8", newline="") as f:
        header = f.readline()
        if not header:
            return np.empty(0), [], np.empty((0, 0), np.float32), 0
        freq = np.array([float(x) for x in header.rstrip("\r\n").split(",")[3:]])
        n = freq.size
        for line in f:
            if progress is not None:
                progress(len(line))
            head = line.split(",", 3)
            if len(head) < 4 or not line.endswith("\n"):
                cut += 1  # linha incompleta (sessão em andamento ou interrompida)
                continue
            vals = np.fromstring(head[3], sep=",", dtype=np.float32)
            if vals.size != n:
                cut += 1
                continue
            keys.append(head[0])
            rows.append(vals)
    mat = np.vstack(rows) if rows else np.empty((0, n), np.float32)
    return freq, keys, mat, cut


def _read_rows(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines = lines[:-1]  # última linha ainda sendo escrita
    return list(csv.DictReader(lines))


def _folder_size(folder: str) -> int:
    total = 0
    for n in os.listdir(folder):
        try:
            total += os.path.getsize(os.path.join(folder, n))
        except OSError:
            pass
    return total


def load_session(folder: str, progress: ProgressFn | None = None, phase: bool = True) -> Session:
    folder = os.path.normpath(folder)
    if not os.path.isdir(folder):
        raise SessionError(f"Pasta não encontrada: {folder}")
    if not is_session_folder(folder):
        raise SessionError("Esta pasta não parece uma sessão de medição contínua do ZVA40 Controller "
                           "(não há features.csv nem arquivos S21_dB.csv, S11_dB.csv...).")

    meta: dict = {}
    mpath = os.path.join(folder, "metadata.json")
    if os.path.exists(mpath):
        try:
            with open(mpath, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            meta = {}

    # ---- arquivos de curvas, agrupados por parte
    files: dict[int, dict[tuple[str, str], str]] = {}
    for name in os.listdir(folder):
        m = _DATA_RE.match(name)
        if not m:
            continue
        param, kind, part = m.group(1).upper(), m.group(2), int(m.group(3) or 1)
        if kind != "dB" and not phase:
            continue
        files.setdefault(part, {})[(param, kind)] = os.path.join(folder, name)
    total = sum(os.path.getsize(p) for d in files.values() for p in d.values()) or 1
    state = {"done": 0, "lines": 0, "name": ""}

    def tick(nbytes: int) -> None:
        state["done"] += nbytes
        state["lines"] += 1
        if progress is not None and state["lines"] % 20 == 0:
            progress(min(state["done"] / total, 1.0), state["name"])

    parts: list[Part] = []
    params: list[str] = []
    truncated = 0
    for number in sorted(files):
        part = None
        for (param, kind), path in sorted(files[number].items(), key=lambda kv: (kv[0][0], kv[0][1] != "dB")):
            state["name"] = os.path.basename(path)
            if progress is not None:
                progress(min(state["done"] / total, 1.0), state["name"])
            freq, keys, mat, cut = _read_matrix(path, tick)
            truncated = max(truncated, cut)
            if part is None:
                part = Part(number, freq)
            if kind == "dB":
                part.db[param] = mat
                part.keys[param] = keys
            else:
                # fase: alinha pelas mesmas linhas do dB (pode ter uma linha a mais/menos)
                ref = part.keys.get(param)
                if ref is not None and ref != keys:
                    idx = {k: r for r, k in enumerate(keys)}
                    aligned = np.full((len(ref), mat.shape[1]), np.nan, np.float32)
                    for r, k in enumerate(ref):
                        if k in idx:
                            aligned[r] = mat[idx[k]]
                    mat = aligned
                part.phase[param] = mat
            if param not in params:
                params.append(param)
        if part is not None:
            first = next(iter(part.keys.values()), [])
            part.times = np.array([_ts(k) for k in first])
            parts.append(part)
    order = ["S11", "S21", "S12", "S22"]
    meta_params = (meta.get("settings") or {}).get("params") or []
    params.sort(key=lambda p: (meta_params.index(p) if p in meta_params else 99,
                               order.index(p) if p in order else 99, p))

    # ---- features.csv define a lista de sweeps (com modo e temperatura)
    feat_rows = _read_rows(os.path.join(folder, "features.csv"))
    index: dict[str, dict[str, tuple[int, int]]] = {}
    for pi, part in enumerate(parts):
        for param, keys in part.keys.items():
            for r, k in enumerate(keys):
                index.setdefault(k, {})[param] = (pi, r)
    if feat_rows:
        stamps = [r.get("timestamp", "") for r in feat_rows]
        # sweep com curva gravada mas cuja linha de features não chegou ao disco
        known = set(stamps)
        extra = sorted((k for k in index if k not in known), key=_ts)
        rows = feat_rows + [{"timestamp": k} for k in extra]
    else:
        rows = [{"timestamp": k} for k in sorted(index, key=_ts)]
    rows.sort(key=lambda r: _ts(r.get("timestamp", "")))

    t = np.array([_ts(r.get("timestamp", "")) for r in rows])
    elapsed = np.array([_num(r.get("elapsed_s", "")) for r in rows])
    if rows and not np.isfinite(elapsed).all() and np.isfinite(t).any():
        elapsed = np.where(np.isfinite(elapsed), elapsed, t - np.nanmin(t))
    sweep_no = np.array([int(_num(r.get("sweep", "")) if r.get("sweep") else i + 1)
                         for i, r in enumerate(rows)])
    mode = [(r.get("mode") or "normal").strip() for r in rows]
    temp = np.array([_num(r.get("temperature_C", "")) for r in rows])
    cal_on = [r.get("cal_on", "") or "" for r in rows]
    locate = [index.get(r.get("timestamp", ""), {}) for r in rows]
    feats: dict[str, Features] = {}
    for p in params:
        fcol, lcol = f"{p}_res_freq_Hz", f"{p}_res_level_dB"
        if rows and fcol in rows[0]:
            feats[p] = Features(np.array([_num(r.get(fcol, "")) for r in rows]),
                                np.array([_num(r.get(lcol, "")) for r in rows]))
        else:
            feats[p] = Features(np.full(len(rows), np.nan), np.full(len(rows), np.nan))

    # ---- temperatura da porta serial, eventos e log
    temp_log = None
    trows = _read_rows(os.path.join(folder, "temperature.csv"))
    if trows:
        temp_log = TemperatureLog(
            t=np.array([_ts(r.get("timestamp", "")) for r in trows]),
            temperature_c=np.array([_num(r.get("temperature_C", "")) for r in trows]),
            setpoint_c=np.array([_num(r.get("setpoint_C", "")) for r in trows]),
            pwm=np.array([_num(r.get("pwm", "")) for r in trows]),
            status=[r.get("status", "") or "" for r in trows],
        )
    events = [(_ts(r.get("timestamp", "")), _num(r.get("elapsed_s", "")), r.get("event", "") or "")
              for r in _read_rows(os.path.join(folder, "events.csv"))]
    log_text = ""
    lpath = os.path.join(folder, "session.log")
    if os.path.exists(lpath):
        with open(lpath, "r", encoding="utf-8", errors="replace") as f:
            log_text = f.read()
    if progress is not None:
        progress(1.0, "")

    return Session(folder=folder, metadata=meta, params=params, t=t, elapsed_s=elapsed,
                   sweep_no=sweep_no, mode=mode, temperature_c=temp, cal_on=cal_on,
                   features=feats, parts=parts, locate=locate, temperature_log=temp_log,
                   events=events, log_text=log_text, size_bytes=_folder_size(folder),
                   truncated_rows=truncated)
