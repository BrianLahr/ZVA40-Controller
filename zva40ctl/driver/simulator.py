"""ZVA40 simulado: responde ao mesmo subconjunto de SCPI usado pelo driver.

Serve para testar e treinar sem o VNA. Simula um sensor ressonante (rejeita-faixa,
como um DGS) cuja ressonância desce devagar e, em certo momento, dá um salto
brusco - parecido com o que acontece quando a água começa a congelar.
"""

from __future__ import annotations

import math
import re
import threading
import time

import numpy as np

try:
    import pyvisa
    from pyvisa import constants as _pc

    def _timeout_error():
        return pyvisa.errors.VisaIOError(_pc.StatusCode.error_timeout)
except Exception:  # pragma: no cover
    def _timeout_error():
        return OSError("timeout")


class SimulatedZVA40:
    is_simulator = True

    def __init__(self, realtime: bool = True, seed: int = 1,
                 f0_hz: float = 2.45e9, step_after_s: float = 90.0):
        self.realtime = realtime
        self.rng = np.random.default_rng(seed)
        self.timeout = 10000
        self.read_termination = "\n"
        self.write_termination = "\n"
        self.resource_name = "SIM::ZVA40"
        self.lock = threading.Lock()
        self.t0 = time.monotonic()
        self.f0_hz = f0_hz
        self.step_after_s = step_after_s
        # estado do instrumento
        self.start = 1e9
        self.stop = 4e9
        self.points = 1001
        self.power = 0.0
        self.ifbw = 10e3
        self.aver = False
        self.aver_count = 10
        self.continuous = True
        self.corr = True
        self.cal = (1e9, 4e9, 1001)
        self.form_binary = False
        self.traces: dict[str, str] = {"Trc1": "S21"}
        self.selected = "Trc1"
        self.errors: list[str] = []
        self.data: dict[str, np.ndarray] = {}
        self.fail_next = 0  # nº de próximas operações que vão dar timeout
        self.sweeps = 0
        self.closed = False
        self.extra_time_s = 0.0  # avança o "relógio" simulado nos testes

    # -------------------------------------------------------------- modelo físico
    def _now(self) -> float:
        return time.monotonic() - self.t0 + self.extra_time_s

    def resonance(self, t: float) -> tuple[float, float]:
        """(frequência de ressonância, profundidade em dB) no instante t."""
        f = self.f0_hz - 2e5 * t  # deriva lenta (resfriamento)
        depth = -25.0
        if t > self.step_after_s:  # transição brusca (congelamento)
            f += 35e6 * (1 - math.exp(-(t - self.step_after_s) / 8.0))
            depth += 8.0 * (1 - math.exp(-(t - self.step_after_s) / 8.0))
        return f, depth

    def _freqs(self) -> np.ndarray:
        return np.linspace(self.start, self.stop, self.points)

    def _compute(self) -> None:
        t = self._now()
        f0, depth = self.resonance(t)
        f = self._freqs()
        q = 60.0
        a = 1 - 10 ** (depth / 20)
        lor = 1.0 / (1 + 2j * q * (f / f0 - 1))
        s21 = (1 - a * lor) * np.exp(-1j * 2 * np.pi * f * 1.2e-9)
        s11 = (0.08 + a * 0.9 * lor) * np.exp(-1j * 2 * np.pi * f * 0.8e-9)
        noise = 10 ** (-80 / 20) * math.sqrt(self.ifbw / 1e3)
        for name, p in self.traces.items():
            base = {"S21": s21, "S12": s21, "S11": s11, "S22": s11}[p]
            n = noise * (self.rng.standard_normal(f.size) + 1j * self.rng.standard_normal(f.size))
            self.data[name] = base + n
        self.sweeps += 1

    def sweep_time(self) -> float:
        return self.points / self.ifbw * 1.3 + 0.02

    # ---------------------------------------------------------------- interface VISA
    def _maybe_fail(self):
        if self.closed:
            raise _timeout_error()
        if self.fail_next > 0:
            self.fail_next -= 1
            raise _timeout_error()

    def write(self, cmd: str):
        with self.lock:
            self._maybe_fail()
            self._handle(cmd.strip(), query=False)

    def query(self, cmd: str) -> str:
        with self.lock:
            self._maybe_fail()
            ans = self._handle(cmd.strip(), query=True)
            if ans is None:
                # como no VNA real: consulta desconhecida -> sem resposta -> timeout
                self.errors.append('-113,"Undefined header"')
                raise _timeout_error()
            return ans

    def query_binary_values(self, cmd, datatype="d", is_big_endian=False, container=list):
        ans = self.query(cmd)
        return container([float(x) for x in ans.split(",")])

    def clear(self):
        pass

    def close(self):
        self.closed = True

    def control_ren(self, *_):
        pass

    # ---------------------------------------------------------------- SCPI
    def _err(self, text):
        self.errors.append(text)

    def _handle(self, cmd: str, query: bool):
        u = cmd.upper()
        arg = cmd.split(" ", 1)[1].strip() if " " in cmd else ""

        def num():
            try:
                return float(arg.split()[0])
            except (ValueError, IndexError):
                self._err('-104,"Data type error"')
                return None

        if u == "*IDN?":
            return "Rohde-Schwarz,ZVA40-4Port,1145.1110k40/100999,4.10 (SIMULADOR)"
        if u == "*OPC?":
            return "1"
        if u == "SYST:ERR?":
            return self.errors.pop(0) if self.errors else '0,"No error"'
        if u.startswith("FORM:BORD"):
            return None if query else ""
        if u.startswith("FORM"):
            self.form_binary = "REAL" in u
            return None if query else ""

        table = {
            "SENS1:FREQ:STAR": "start", "SENS1:FREQ:STOP": "stop",
            "SENS1:SWE:POIN": "points", "SOUR1:POW": "power", "SENS1:BAND": "ifbw",
        }
        for key, attr in table.items():
            if u == key + "?":
                v = getattr(self, attr)
                return str(int(v)) if attr == "points" else repr(float(v))
            if u.startswith(key + " "):
                v = num()
                if v is None:
                    return ""
                if attr == "power" and not (-40 <= v <= 10):
                    self._err('-222,"Data out of range"')
                    v = min(10.0, max(-40.0, v))
                if attr in ("start", "stop") and not (10e6 <= v <= 40e9):
                    self._err('-222,"Data out of range"')
                    v = min(40e9, max(10e6, v))
                if attr == "points":
                    v = int(min(60001, max(2, v)))
                setattr(self, attr, v)
                return ""
        if u == "SENS1:SWE:TIME?":
            return repr(self.sweep_time())
        if u == "SENS1:AVER:STAT?":
            return "1" if self.aver else "0"
        if u == "SENS1:AVER:COUN?":
            return str(self.aver_count)
        if u == "SENS1:CORR:STAT?":
            return "1" if self.corr else "0"
        if u == "SENS1:CORR:DATA:PAR?":
            return f"{self.cal[0]:.0f},{self.cal[1]:.0f},{self.cal[2]},0,LIN"
        if u.startswith("INIT1:CONT"):
            self.continuous = arg.upper() in ("ON", "1")
            return ""
        if u == "INIT1:IMM":
            st = self.sweep_time()
            if self.realtime:
                time.sleep(min(st, 2.0))
            self._compute()
            return ""
        if u == "CALC1:PAR:CAT?":
            return "'" + ",".join(f"{k},{v}" for k, v in self.traces.items()) + "'"
        if u.startswith("CALC1:PAR:SDEF"):
            m = re.findall(r"'([^']*)'", cmd)
            if len(m) == 2:
                self.traces[m[0]] = m[1].upper()
            return ""
        if u.startswith("CALC1:PAR:MEAS"):
            m = re.findall(r"'([^']*)'", cmd)
            if len(m) == 2 and m[0] in self.traces:
                self.traces[m[0]] = m[1].upper()
            return ""
        if u.startswith("CALC1:PAR:SEL"):
            m = re.findall(r"'([^']*)'", cmd)
            if m and m[0] in self.traces:
                self.selected = m[0]
            else:
                self._err('-114,"Header suffix out of range"')
            return ""
        if u.startswith("DISP:WIND1:TRAC:EFE"):
            return ""
        if u == "CALC1:DATA:STIM?":
            return ",".join(repr(float(x)) for x in self._freqs())
        if u == "CALC1:DATA? SDAT":
            if self.selected not in self.data:
                self._compute()
            z = self.data[self.selected]
            out = np.empty(z.size * 2)
            out[0::2], out[1::2] = z.real, z.imag
            return ",".join(f"{x:.9e}" for x in out)

        if query:
            return None
        self._err('-113,"Undefined header"')
        return ""
