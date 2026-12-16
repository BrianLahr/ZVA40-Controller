"""Gravação dos dados em disco.

Medição contínua -> uma pasta por sessão:
    metadata.json          configuração, instrumento, calibração, versões
    S21_dB.csv             uma linha por sweep: timestamp, tempo, temperatura, valores
    S21_phase_deg.csv      idem, fase em graus
    (o mesmo para cada parâmetro medido)
    features.csv           ressonância, nível, modo, calibração, por sweep
    events.csv             eventos marcados pelo usuário e falhas de comunicação
    temperature.csv        todas as leituras da porta serial (Arduino), ~1 por segundo
    session.log            log completo da sessão

Cada linha é gravada e forçada para o disco assim que o sweep termina, então uma
queda de energia ou travamento perde no máximo o sweep em andamento.
"""

from __future__ import annotations

import csv
import json
import os
import re
import threading
from datetime import datetime

import numpy as np

from ..models import SweepResult, to_db, to_phase_deg


def safe_name(text: str) -> str:
    text = re.sub(r"[^\w\-. ]+", "_", text.strip(), flags=re.UNICODE)
    return re.sub(r"\s+", "_", text) or "sessao"


def _fmt(v, spec="{:.6f}"):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return ""
    return spec.format(v)


class _Csv:
    def __init__(self, path: str, header: list[str], fsync_every: int = 1):
        self.path = path
        self.f = open(path, "w", newline="", encoding="utf-8")
        self.w = csv.writer(self.f)
        self.fsync_every = max(1, fsync_every)
        self._pending = 0
        self.w.writerow(header)
        self.flush()

    def row(self, values: list) -> None:
        self.w.writerow(values)
        self._pending += 1
        if self._pending >= self.fsync_every:
            self.flush()
        else:
            self.f.flush()

    def flush(self) -> None:
        self._pending = 0
        self.f.flush()
        try:
            os.fsync(self.f.fileno())
        except OSError:
            pass

    def close(self) -> None:
        try:
            self.flush()
            self.f.close()
        except Exception:
            pass


class SessionWriter:
    def __init__(self, base_dir: str, session_name: str, params: tuple[str, ...],
                 freq_hz: np.ndarray, metadata: dict):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.folder = os.path.join(base_dir, f"{stamp}_{safe_name(session_name)}")
        os.makedirs(self.folder, exist_ok=True)
        self.params = params
        self.metadata = dict(metadata)
        self.part = 1
        self._open_data_files(freq_hz)
        self.features = _Csv(os.path.join(self.folder, "features.csv"), self._feature_header())
        self.events = _Csv(os.path.join(self.folder, "events.csv"),
                           ["timestamp", "elapsed_s", "event"])
        self.log_file = open(os.path.join(self.folder, "session.log"), "a", encoding="utf-8")
        self.temperature: _Csv | None = None
        self._temp_lock = threading.Lock()
        self._write_metadata()

    # ------------------------------------------------------------------ arquivos
    def _suffix(self) -> str:
        return "" if self.part == 1 else f"_part{self.part}"

    def _open_data_files(self, freq_hz: np.ndarray) -> None:
        self.freq_hz = np.asarray(freq_hz, dtype=float)
        header = ["timestamp", "elapsed_s", "temperature_C"] + [f"{f:.12g}" for f in self.freq_hz]
        self.data: dict[str, tuple[_Csv, _Csv]] = {}
        for p in self.params:
            self.data[p] = (
                _Csv(os.path.join(self.folder, f"{p}_dB{self._suffix()}.csv"), header),
                _Csv(os.path.join(self.folder, f"{p}_phase_deg{self._suffix()}.csv"), header),
            )
        self.metadata.setdefault("data_files", []).append({
            "part": self.part,
            "points": int(self.freq_hz.size),
            "start_hz": float(self.freq_hz[0]) if self.freq_hz.size else None,
            "stop_hz": float(self.freq_hz[-1]) if self.freq_hz.size else None,
            "files": [os.path.basename(c.path) for pair in self.data.values() for c in pair],
        })

    def _feature_header(self) -> list[str]:
        cols = ["timestamp", "elapsed_s", "sweep", "mode", "temperature_C", "cal_on"]
        for p in self.params:
            cols += [f"{p}_res_freq_Hz", f"{p}_res_level_dB"]
        return cols

    def _write_metadata(self) -> None:
        path = os.path.join(self.folder, "metadata.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.metadata, f, indent=2, ensure_ascii=False, default=str)
        os.replace(tmp, path)

    def update_metadata(self, **kv) -> None:
        self.metadata.update(kv)
        self._write_metadata()

    def rollover(self, freq_hz: np.ndarray) -> None:
        """O eixo de frequência mudou: continua em novos arquivos *_partN.csv."""
        for a, b in self.data.values():
            a.close()
            b.close()
        self.part += 1
        self._open_data_files(freq_hz)
        self._write_metadata()

    # ------------------------------------------------------------------ escrita
    def write_sweep(self, r: SweepResult) -> None:
        ts = r.timestamp.isoformat(timespec="milliseconds")
        lead = [ts, f"{r.elapsed_s:.3f}", _fmt(r.temperature_c, "{:.3f}")]
        for p, (f_db, f_ph) in self.data.items():
            z = r.traces.get(p)
            if z is None:
                continue
            f_db.row(lead + [f"{v:.6f}" for v in to_db(z)])
            f_ph.row(lead + [f"{v:.4f}" for v in to_phase_deg(z)])
        row = [ts, f"{r.elapsed_s:.3f}", r.sweep_index, r.mode,
               _fmt(r.temperature_c, "{:.3f}"),
               "" if r.cal_on is None else int(r.cal_on)]
        for p in self.params:
            ex = r.features.get(p)
            row += [_fmt(ex.freq_hz if ex else None, "{:.1f}"),
                    _fmt(ex.level_db if ex else None, "{:.4f}")]
        self.features.row(row)

    def open_temperature_log(self) -> None:
        """temperature.csv: TODAS as leituras da porta serial (~1 por segundo)."""
        with self._temp_lock:
            if self.temperature is None:
                self.temperature = _Csv(os.path.join(self.folder, "temperature.csv"),
                                        ["timestamp", "elapsed_s", "temperature_C", "setpoint_C",
                                         "pwm", "status", "raw"],
                                        fsync_every=10)

    def write_temperature(self, when: datetime, elapsed_s: float, temperature_c, setpoint_c,
                          pwm, status: str, raw: str) -> None:
        """Chamado pela thread da porta serial (por isso o lock)."""
        with self._temp_lock:
            if self.temperature is None:
                return
            self.temperature.row([when.isoformat(timespec="milliseconds"), f"{elapsed_s:.3f}",
                                  _fmt(temperature_c, "{:.3f}"), _fmt(setpoint_c, "{:.2f}"),
                                  _fmt(pwm, "{:.2f}"), status, raw])

    def close_temperature_log(self) -> None:
        with self._temp_lock:
            if self.temperature is not None:
                self.temperature.close()
                self.temperature = None

    def write_event(self, when: datetime, elapsed_s: float, text: str) -> None:
        self.events.row([when.isoformat(timespec="milliseconds"), f"{elapsed_s:.3f}", text])

    def log(self, line: str) -> None:
        try:
            self.log_file.write(line + "\n")
            self.log_file.flush()
        except Exception:
            pass

    def close(self, **final_metadata) -> None:
        if final_metadata:
            self.update_metadata(**final_metadata)
        self.close_temperature_log()
        for a, b in self.data.values():
            a.close()
            b.close()
        self.features.close()
        self.events.close()
        try:
            self.log_file.close()
        except Exception:
            pass


def save_curves(path: str, curves: list[SweepResult], metadata: dict) -> list[str]:
    """Salva as curvas do modo "uma medição".

    Curvas com o mesmo eixo de frequência vão para um único CSV (colunas
    <rótulo>_<param>_dB e _deg). Se os eixos forem diferentes, gera um arquivo
    por eixo (sufixo _2, _3...). Os metadados vão num .json com o mesmo nome.
    Devolve os caminhos gravados.
    """
    if not curves:
        return []
    groups: list[list[SweepResult]] = []
    for c in curves:
        for g in groups:
            if g[0].freq_hz.shape == c.freq_hz.shape and np.allclose(g[0].freq_hz, c.freq_hz):
                g.append(c)
                break
        else:
            groups.append([c])

    base, ext = os.path.splitext(path)
    ext = ext or ".csv"
    written = []
    for gi, group in enumerate(groups):
        p = f"{base}{'' if gi == 0 else f'_{gi + 1}'}{ext}"
        header = ["frequency_Hz"]
        cols = []
        used = set()
        for c in group:
            label = safe_name(c.label or f"curva{c.sweep_index}")
            while label in used:
                label += "_"
            used.add(label)
            for param, z in c.traces.items():
                header += [f"{label}_{param}_dB", f"{label}_{param}_deg"]
                cols += [to_db(z), to_phase_deg(z)]
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            for i, fr in enumerate(group[0].freq_hz):
                w.writerow([f"{fr:.12g}"] + [f"{col[i]:.6f}" for col in cols])
        meta = dict(metadata)
        meta["curves"] = [{
            "label": c.label, "timestamp": c.timestamp.isoformat(timespec="milliseconds"),
            "params": list(c.traces), "temperature_C": c.temperature_c, "cal_on": c.cal_on,
            "settings": c.features.get("_settings"), "cal": c.features.get("_cal"),
        } for c in group]
        with open(os.path.splitext(p)[0] + ".json", "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, ensure_ascii=False, default=str)
        written.append(p)
    return written
