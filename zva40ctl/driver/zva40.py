"""Driver do R&S ZVA40 via VISA (SCPI).

Regras deste driver:
- Usa traços próprios (prefixo ZCTL_) no canal 1, para não mexer nos traços do usuário.
- Lê sempre dados complexos corrigidos (SDAT), então o formato da tela do VNA não importa.
- Só altera frequência, pontos, potência e IFBW quando apply_config() é chamado.
- Converte toda falha de comunicação em CommError, para a camada de aquisição tratar.
"""

from __future__ import annotations

import logging
import re

import numpy as np

from ..models import CalInfo, InstrumentState, SweepConfig

log = logging.getLogger(__name__)

TRACE_PREFIX = "ZCTL_"
SIM_ADDRESS = "SIM::ZVA40"


class InstrumentError(Exception):
    """O instrumento recusou algo (erro SCPI) ou respondeu algo inesperado."""


class CommError(InstrumentError):
    """Falha de comunicação (timeout, GPIB desconectado, etc.)."""


def _visa_errors() -> tuple[type[BaseException], ...]:
    try:
        import pyvisa

        return (pyvisa.errors.VisaIOError, pyvisa.errors.InvalidSession, OSError)
    except Exception:  # pragma: no cover - pyvisa sempre está instalado
        return (OSError,)


_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?")


def _floats(text: str) -> list[float]:
    return [float(x) for x in _NUM_RE.findall(text)]


class ZVA40:
    def __init__(self, resource, address: str = "", binary: bool = False,
                 base_timeout_ms: int = 10000):
        self.res = resource
        self.address = address
        self.binary = binary
        self.base_timeout_ms = base_timeout_ms
        self._cal_par_supported: bool | None = None
        self._visa_errors = _visa_errors()
        try:
            self.res.write_termination = "\n"
            self.res.read_termination = "\n"
        except Exception:
            pass
        self.res.timeout = base_timeout_ms

    # ------------------------------------------------------------------ abertura
    @classmethod
    def open(cls, address: str, resource_manager=None, simulator=None,
             binary: bool = False, base_timeout_ms: int = 10000) -> "ZVA40":
        """Abre o instrumento. Use address=SIM_ADDRESS para o simulador."""
        if address.upper().startswith("SIM"):
            from .simulator import SimulatedZVA40

            res = simulator or SimulatedZVA40()
        else:
            import pyvisa

            rm = resource_manager or pyvisa.ResourceManager()
            try:
                res = rm.open_resource(address)
            except _visa_errors() as e:
                msg = f"Não foi possível abrir {address}: {e}"
                hint = connection_hint(str(e))
                raise CommError(f"{msg}\n\n{hint}" if hint else msg) from e
        return cls(res, address=address, binary=binary, base_timeout_ms=base_timeout_ms)

    @property
    def simulated(self) -> bool:
        return getattr(self.res, "is_simulator", False)

    def close(self, release_to_local: bool = True) -> None:
        """Devolve o VNA ao sweep contínuo e ao painel frontal, e fecha a sessão."""
        if release_to_local:
            try:
                self.write("INIT1:CONT ON")
            except Exception:
                pass
            try:
                import pyvisa.constants as pc

                self.res.control_ren(pc.RENLineOperation.deassert_gtl)
            except Exception:
                pass
        try:
            self.res.close()
        except Exception:
            pass

    # ----------------------------------------------------------- I/O de baixo nível
    def write(self, cmd: str) -> None:
        log.debug(">> %s", cmd)
        try:
            self.res.write(cmd)
        except self._visa_errors as e:
            raise CommError(f"{cmd}: {e}") from e

    def query(self, cmd: str, timeout_ms: int | None = None) -> str:
        log.debug(">> %s", cmd)
        old = self.res.timeout
        if timeout_ms is not None:
            self.res.timeout = timeout_ms
        try:
            ans = self.res.query(cmd).strip()
        except self._visa_errors as e:
            raise CommError(f"{cmd}: {e}") from e
        finally:
            if timeout_ms is not None:
                self.res.timeout = old
        log.debug("<< %s", ans[:200])
        return ans

    def clear(self) -> None:
        """Device clear: limpa buffers de E/S presos depois de um timeout."""
        try:
            self.res.clear()
        except Exception:
            pass

    def errors(self) -> list[str]:
        """Esvazia a fila de erros SCPI do instrumento."""
        out = []
        for _ in range(30):
            ans = self.query("SYST:ERR?")
            if ans.startswith("0") or ans.startswith("+0"):
                break
            out.append(ans)
        return out

    # ----------------------------------------------------------------- identidade
    def idn(self) -> str:
        return self.query("*IDN?")

    def state(self) -> InstrumentState:
        st = InstrumentState(idn=self.idn(), address=self.address, simulated=self.simulated)
        try:
            st.averaging_on = self.query("SENS1:AVER:STAT?").strip() in ("1", "ON")
            st.averaging_count = int(float(self.query("SENS1:AVER:COUN?")))
        except CommError:
            raise
        except Exception:
            pass
        return st

    # ------------------------------------------------------------- configuração
    def read_config(self) -> SweepConfig:
        """Lê o estímulo atual do canal 1."""
        return SweepConfig(
            start_hz=float(self.query("SENS1:FREQ:STAR?")),
            stop_hz=float(self.query("SENS1:FREQ:STOP?")),
            points=int(float(self.query("SENS1:SWE:POIN?"))),
            power_dbm=float(self.query("SOUR1:POW?")),
            ifbw_hz=float(self.query("SENS1:BAND?")),
        )

    def apply_config(self, cfg: SweepConfig) -> tuple[SweepConfig, list[str]]:
        """Envia o estímulo e devolve (valores realmente aceitos, erros SCPI)."""
        self.errors()  # começa com a fila limpa
        self.write(f"SENS1:FREQ:STAR {cfg.start_hz:.6f}")
        self.write(f"SENS1:FREQ:STOP {cfg.stop_hz:.6f}")
        self.write(f"SENS1:SWE:POIN {int(cfg.points)}")
        self.write(f"SOUR1:POW {cfg.power_dbm:.2f}")
        self.write(f"SENS1:BAND {cfg.ifbw_hz:.3f}")
        self.query("*OPC?")
        errs = self.errors()
        return self.read_config(), errs

    def prepare(self, params: tuple[str, ...]) -> np.ndarray:
        """Cria/seleciona os traços, define o formato de transferência e coloca
        o canal em modo single sweep. Devolve o eixo de frequências."""
        self.ensure_traces(params)
        if self.binary:
            self.write("FORM REAL,64")
            self.write("FORM:BORD SWAP")
        else:
            self.write("FORM ASC")
        self.write("INIT1:CONT OFF")
        self.query("*OPC?")
        return self.stimulus()

    def trace_catalog(self) -> dict[str, str]:
        """Nome do traço -> parâmetro, para o canal 1."""
        ans = self.query("CALC1:PAR:CAT?").strip().strip("'\"")
        items = [x.strip() for x in ans.split(",") if x.strip()]
        return {items[i]: items[i + 1] for i in range(0, len(items) - 1, 2)}

    def ensure_traces(self, params: tuple[str, ...]) -> None:
        cat = self.trace_catalog()
        for p in params:
            name = TRACE_PREFIX + p
            if name not in cat:
                self.write(f"CALC1:PAR:SDEF '{name}', '{p}'")
                # Mostra o traço na janela 1 (um erro aqui só vai para a fila SCPI).
                self.write(f"DISP:WIND1:TRAC:EFE '{name}'")
            elif cat[name].upper() != p:
                self.write(f"CALC1:PAR:SEL '{name}'")
                self.write(f"CALC1:PAR:MEAS '{name}', '{p}'")
        self.query("*OPC?")
        errs = self.errors()
        if errs:
            log.warning("Avisos ao preparar traços: %s", errs)

    # ------------------------------------------------------------------ medição
    def stimulus(self) -> np.ndarray:
        if self.binary:
            return self._binary_query("CALC1:DATA:STIM?")
        return np.array(_floats(self.query("CALC1:DATA:STIM?")))

    def sweep_time_s(self) -> float:
        try:
            return float(self.query("SENS1:SWE:TIME?"))
        except (ValueError, InstrumentError):
            return 1.0

    def sweep(self, sweep_time_s: float | None = None) -> None:
        """Dispara um sweep e espera terminar (com timeout proporcional)."""
        st = self.sweep_time_s() if sweep_time_s is None else sweep_time_s
        timeout_ms = int(max(self.base_timeout_ms, (st * 3 + 10) * 1000))
        self.write("INIT1:IMM")
        self.query("*OPC?", timeout_ms=timeout_ms)

    def read_trace(self, param: str) -> np.ndarray:
        """Dados complexos corrigidos do traço do parâmetro."""
        self.write(f"CALC1:PAR:SEL '{TRACE_PREFIX + param}'")
        if self.binary:
            raw = self._binary_query("CALC1:DATA? SDAT")
        else:
            raw = np.array(_floats(self.query("CALC1:DATA? SDAT")))
        if raw.size % 2:
            raise InstrumentError(f"Resposta SDAT com tamanho ímpar ({raw.size})")
        return raw[0::2] + 1j * raw[1::2]

    def measure(self, params: tuple[str, ...], sweep_time_s: float | None = None
                ) -> dict[str, np.ndarray]:
        self.sweep(sweep_time_s)
        return {p: self.read_trace(p) for p in params}

    def _binary_query(self, cmd: str) -> np.ndarray:
        try:
            return np.asarray(self.res.query_binary_values(
                cmd, datatype="d", is_big_endian=False, container=np.array))
        except self._visa_errors as e:
            raise CommError(f"{cmd}: {e}") from e

    # --------------------------------------------------------------- calibração
    def correction_on(self) -> bool | None:
        try:
            return self.query("SENS1:CORR:STAT?").strip() in ("1", "ON")
        except CommError:
            raise
        except Exception:
            return None

    def cal_info(self, current: SweepConfig | None = None) -> CalInfo:
        """Estado da calibração do canal 1, comparado com o estímulo atual."""
        enabled = self.correction_on()
        info = CalInfo(enabled=enabled)
        if enabled is False:
            info.status = "off"
            info.detail = "Correção desligada no canal 1."
            return info

        cal = self._cal_stimulus()
        if cal is None:
            info.status = "on_unverified" if enabled else "unknown"
            info.detail = "Correção ligada; o firmware não informou a faixa calibrada."
            return info
        info.cal_start_hz, info.cal_stop_hz, info.cal_points = cal
        cur = current or self.read_config()
        same = (abs(cur.start_hz - cal[0]) < 1 and abs(cur.stop_hz - cal[1]) < 1
                and cur.points == cal[2])
        if same:
            info.status = "ok"
            info.detail = "Estímulo igual ao da calibração."
        elif cal[0] - 1 <= cur.start_hz and cur.stop_hz <= cal[1] + 1:
            info.status = "interpolated"
            info.detail = "Estímulo diferente do calibrado: o VNA está interpolando a calibração."
        else:
            info.status = "off"
            info.detail = "Faixa fora da calibrada: a correção não vale para esta faixa."
        return info

    def cal_config(self) -> SweepConfig | None:
        """Estímulo usado na calibração (para preencher a interface)."""
        cal = self._cal_stimulus()
        if cal is None:
            return None
        cur = self.read_config()
        return SweepConfig(start_hz=cal[0], stop_hz=cal[1], points=cal[2],
                           power_dbm=cur.power_dbm, ifbw_hz=cur.ifbw_hz)

    def _cal_stimulus(self) -> tuple[float, float, int] | None:
        """Tenta SENS1:CORR:DATA:PAR? (start, stop, pontos, ...). Se o firmware
        não tiver esse comando, lembra disso e não pergunta de novo."""
        if self._cal_par_supported is False:
            return None
        try:
            ans = self.query("SENS1:CORR:DATA:PAR?", timeout_ms=3000)
            nums = _floats(ans)
            if len(nums) < 3:
                raise InstrumentError(ans)
            self._cal_par_supported = True
            return nums[0], nums[1], int(nums[2])
        except InstrumentError:
            self._cal_par_supported = False
            self.clear()
            try:
                self.errors()
            except InstrumentError:
                pass
            return None


def connection_hint(error_text: str) -> str:
    """Explica em português o que fazer para os erros de conexão VISA mais comuns."""
    e = error_text.upper()
    if "INTF_NUM_NCONFIG" in e or "NCONFIG" in e:
        return ("O que significa: o NI-VISA não encontrou nenhuma placa/adaptador GPIB "
                "funcionando neste computador (a interface GPIB0 não existe).\n"
                "Verifique:\n"
                "• o adaptador GPIB-USB está ligado no USB e no cabo GPIB do VNA;\n"
                "• no Gerenciador de Dispositivos o adaptador aparece sem ponto de "
                "exclamação (com exclamação = driver não instalado);\n"
                "• no NI MAX o adaptador aparece em 'Devices and Interfaces' como GPIB0.\n"
                "Se o adaptador for de outro modelo, instale o driver NI-488.2 compatível "
                "com ele.")
    if "RSRC_NFOUND" in e:
        return ("O que significa: o adaptador GPIB existe, mas ninguém respondeu nesse "
                "endereço. Confira se o VNA está ligado, se o cabo GPIB está encaixado e "
                "o endereço GPIB do VNA (Setup → Remote Settings, normalmente 20).")
    if "TMO" in e or "TIMEOUT" in e:
        return ("O que significa: o VNA não respondeu a tempo. Confira o cabo, o endereço "
                "GPIB e se outro programa (v2/v3, NI MAX) não está usando o VNA.")
    if "RSRC_BUSY" in e or "LOCKED" in e:
        return "O que significa: outro programa está usando o VNA. Feche a v2/v3 e o NI MAX."
    if "LIBRARY_NFOUND" in e or "VISA" in e and "NOT FOUND" in e:
        return "O que significa: o NI-VISA não está instalado neste computador."
    return ""

