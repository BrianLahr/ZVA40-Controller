"""Atualização automática.

O programa lê um "manifesto" (latest.json) num canal de atualização, que pode ser:
  - uma URL (por exemplo, o último release de um repositório público no GitHub:
    https://github.com/<dono>/<repo>/releases/latest/download/latest.json)
  - uma pasta local ou de rede (\\\\servidor\\compartilhamento\\ZVA40), que contém latest.json

Formato do latest.json (gerado por tools/release.ps1):
    {
      "version": "4.1.0",
      "installer": "ZVA40_Controller_Setup_4.1.0.exe",   # relativo ao manifesto, ou URL
      "sha256": "…", "size": 123456,
      "notes": "Novidades desta versão…",
      "published": "2026-12-20"
    }

Se houver versão mais nova, o instalador é baixado, conferido (SHA-256 e tamanho)
e executado em modo silencioso. O próprio instalador fecha/espera o programa,
atualiza a instalação no lugar e abre o programa de novo.
Este módulo não depende de Qt.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from . import __version__

# Canal padrão. Pode ser trocado na interface (Sobre > Atualizações) ou pela
# variável de ambiente ZVA40_UPDATE_FEED.
DEFAULT_FEED = "https://github.com/BrianLahr/ZVA40-Controller-releases/releases/latest/download/latest.json"
USER_AGENT = f"ZVA40Controller/{__version__}"
MUTEX_NAME = "ZVA40ControllerMutex"
VIEWER_MUTEX_NAME = "ZVA40ControllerViewerMutex"  # só o visualizador de sessões aberto


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    version: str
    installer: str          # URL ou caminho absoluto, já resolvido
    sha256: str
    size: int | None
    notes: str = ""
    published: str = ""


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", (v or "").split("+")[0])
    if not nums:
        raise UpdateError(f"Versão inválida: {v!r}")
    out = [int(n) for n in nums[:4]]
    while len(out) < 3:
        out.append(0)
    return tuple(out)


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def feed_from_env(stored: str | None) -> str:
    return os.environ.get("ZVA40_UPDATE_FEED") or (stored or "").strip() or DEFAULT_FEED


def _is_url(s: str) -> bool:
    return urllib.parse.urlparse(s).scheme in ("http", "https", "file")


def _read(location: str, timeout: float) -> bytes:
    if _is_url(location):
        req = urllib.request.Request(location, headers={"User-Agent": USER_AGENT,
                                                        "Cache-Control": "no-cache"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(2_000_000)
        except Exception as e:  # noqa: BLE001
            raise UpdateError(f"Não foi possível ler {location}: {e}") from e
    try:
        with open(location, "rb") as f:
            return f.read(2_000_000)
    except OSError as e:
        raise UpdateError(f"Não foi possível ler {location}: {e}") from e


def fetch_manifest(feed: str, timeout: float = 8.0) -> UpdateInfo:
    """Lê o manifesto do canal e resolve o caminho do instalador."""
    feed = feed.strip()
    if not _is_url(feed) and os.path.isdir(feed):
        feed = os.path.join(feed, "latest.json")
    raw = _read(feed, timeout)
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        version = str(data["version"])
        installer = str(data["installer"])
        sha = str(data["sha256"]).lower()
    except (ValueError, KeyError, UnicodeDecodeError) as e:
        raise UpdateError(f"Manifesto inválido em {feed}: {e}") from e
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise UpdateError("Manifesto sem SHA-256 válido.")
    parse_version(version)
    if not _is_url(installer) and not os.path.isabs(installer):
        if _is_url(feed):
            installer = urllib.parse.urljoin(feed, urllib.parse.quote(installer))
        else:
            installer = os.path.join(os.path.dirname(os.path.abspath(feed)), installer)
    size = data.get("size")
    return UpdateInfo(version=version, installer=installer, sha256=sha,
                      size=int(size) if size else None,
                      notes=str(data.get("notes", "")), published=str(data.get("published", "")))


def check(feed: str, local: str = __version__, timeout: float = 8.0) -> UpdateInfo | None:
    """Devolve UpdateInfo se houver versão mais nova, senão None."""
    info = fetch_manifest(feed, timeout)
    return info if is_newer(info.version, local) else None


def download(info: UpdateInfo, dest_dir: str | None = None,
             progress: Callable[[int, int], None] | None = None,
             cancel: threading.Event | None = None, timeout: float = 30.0) -> str:
    """Baixa o instalador e confere SHA-256/tamanho. Devolve o caminho local."""
    dest_dir = dest_dir or os.path.join(tempfile.gettempdir(), "ZVA40Controller", "updates")
    os.makedirs(dest_dir, exist_ok=True)
    name = os.path.basename(urllib.parse.urlparse(info.installer).path) if _is_url(info.installer) \
        else os.path.basename(info.installer)
    name = re.sub(r"[^\w.\-]", "_", urllib.parse.unquote(name)) or "ZVA40_Controller_Setup.exe"
    final = os.path.join(dest_dir, name)
    part = final + ".part"
    h = hashlib.sha256()
    done = 0
    total = info.size or 0
    try:
        if _is_url(info.installer):
            req = urllib.request.Request(info.installer, headers={"User-Agent": USER_AGENT})
            src = urllib.request.urlopen(req, timeout=timeout)
            total = total or int(src.headers.get("Content-Length") or 0)
        else:
            src = open(info.installer, "rb")
            total = total or os.path.getsize(info.installer)
        with src, open(part, "wb") as out:
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateError("Download cancelado.")
                chunk = src.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except UpdateError:
        _silent_remove(part)
        raise
    except Exception as e:  # noqa: BLE001
        _silent_remove(part)
        raise UpdateError(f"Falha ao baixar o instalador: {e}") from e

    if info.size and done != info.size:
        _silent_remove(part)
        raise UpdateError(f"Tamanho incorreto ({done} bytes, esperado {info.size}).")
    if h.hexdigest() != info.sha256:
        _silent_remove(part)
        raise UpdateError("O arquivo baixado não confere com o SHA-256 do manifesto. "
                          "A atualização foi cancelada por segurança.")
    _silent_remove(final)
    shutil.move(part, final)
    return final


def _silent_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def installer_args(relaunch: bool = True) -> str:
    # /SILENT: mostra só a barra de progresso. /RELAUNCH=1: o instalador abre o
    # programa de novo no final (ver instalar.iss).
    args = ["/SILENT", "/NORESTART", "/NOCANCEL", f"/LOG={_log_path()}"]
    if relaunch:
        args.append("/RELAUNCH=1")
    return " ".join(f'"{a}"' if " " in a else a for a in args)


def _log_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "ZVA40Controller", "logs")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "update_install.log")


def launch_installer(path: str, relaunch: bool = True) -> None:
    """Executa o instalador (com pedido de elevação do Windows, se necessário)."""
    if sys.platform != "win32":
        raise UpdateError("A atualização automática só funciona no Windows.")
    import ctypes

    rc = ctypes.windll.shell32.ShellExecuteW(None, "open", path, installer_args(relaunch), None, 1)
    if rc <= 32:
        raise UpdateError("O instalador não foi iniciado (permissão de administrador negada?).")


class SingleInstance:
    """Mutex nomeado: impede duas cópias abertas (duas cópias brigariam pelo GPIB)
    e permite que o instalador espere o programa fechar."""

    def __init__(self, name: str = MUTEX_NAME):
        self.handle = None
        self.already_running = False
        if sys.platform != "win32":
            return
        import ctypes

        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = ctypes.c_void_p
        self.handle = k32.CreateMutexW(None, False, name)
        self.already_running = k32.GetLastError() == 183  # ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self.handle:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self.handle))
            self.handle = None
