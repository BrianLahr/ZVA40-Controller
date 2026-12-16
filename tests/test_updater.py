"""Testes da atualização automática (sem rede: canal em pasta local e file://)."""

import hashlib
import json
import pathlib
import threading

import pytest

from zva40ctl import __version__, updater


def make_feed(folder: pathlib.Path, version="99.0.0", payload=b"instalador" * 1000, sha=None,
              size=True):
    inst = folder / f"ZVA40_Controller_Setup_{version}.exe"
    inst.write_bytes(payload)
    data = {"version": version, "installer": inst.name,
            "sha256": sha or hashlib.sha256(payload).hexdigest(), "notes": "novidades"}
    if size:
        data["size"] = len(payload)
    (folder / "latest.json").write_text(json.dumps(data), encoding="utf-8")
    return inst


def test_versions():
    assert updater.parse_version("v4.1") == (4, 1, 0)
    assert updater.is_newer("4.0.1", "4.0.0")
    assert updater.is_newer("4.10.0", "4.9.9")
    assert not updater.is_newer("4.0.0", "4.0.0")
    assert not updater.is_newer("3.9.9", "4.0.0")
    with pytest.raises(updater.UpdateError):
        updater.parse_version("abc")


def test_check_folder_feed(tmp_path):
    inst = make_feed(tmp_path)
    info = updater.check(str(tmp_path))
    assert info.version == "99.0.0" and info.installer == str(inst) and info.notes == "novidades"
    make_feed(tmp_path, version=__version__)
    assert updater.check(str(tmp_path)) is None


def test_check_file_url(tmp_path):
    make_feed(tmp_path)
    url = (tmp_path / "latest.json").as_uri()
    info = updater.check(url)
    assert info.installer.startswith("file:") and info.installer.endswith(".exe")


def test_download_ok_and_progress(tmp_path):
    src = tmp_path / "feed"
    src.mkdir()
    make_feed(src)
    info = updater.check(str(src))
    seen = []
    path = updater.download(info, dest_dir=str(tmp_path / "dl"), progress=lambda d, t: seen.append((d, t)))
    assert pathlib.Path(path).read_bytes() == b"instalador" * 1000
    assert seen[-1] == (10000, 10000)


def test_download_via_file_url(tmp_path):
    src = tmp_path / "feed"
    src.mkdir()
    make_feed(src)
    info = updater.check((src / "latest.json").as_uri())
    path = updater.download(info, dest_dir=str(tmp_path / "dl"))
    assert pathlib.Path(path).stat().st_size == 10000


def test_download_rejects_tampered_file(tmp_path):
    src = tmp_path / "feed"
    src.mkdir()
    make_feed(src, sha="0" * 64)
    info = updater.check(str(src))
    with pytest.raises(updater.UpdateError, match="SHA-256"):
        updater.download(info, dest_dir=str(tmp_path / "dl"))
    assert not list((tmp_path / "dl").iterdir())   # nada sobra


def test_download_cancel(tmp_path):
    src = tmp_path / "feed"
    src.mkdir()
    make_feed(src, payload=b"x" * 2_000_000)
    info = updater.check(str(src))
    ev = threading.Event()
    ev.set()
    with pytest.raises(updater.UpdateError, match="cancelado"):
        updater.download(info, dest_dir=str(tmp_path / "dl"), cancel=ev)


def test_bad_manifest(tmp_path):
    (tmp_path / "latest.json").write_text('{"version": "5.0"}', encoding="utf-8")
    with pytest.raises(updater.UpdateError, match="Manifesto"):
        updater.check(str(tmp_path))


def test_unreachable_feed(tmp_path):
    with pytest.raises(updater.UpdateError):
        updater.check(str(tmp_path / "nao_existe" / "latest.json"))


def test_single_instance():
    a = updater.SingleInstance("ZVA40ControllerMutex_pytest")
    b = updater.SingleInstance("ZVA40ControllerMutex_pytest")
    assert not a.already_running and b.already_running
    b.release()
    a.release()
    c = updater.SingleInstance("ZVA40ControllerMutex_pytest")
    assert not c.already_running
    c.release()


def test_installer_args():
    args = updater.installer_args(True)
    assert "/SILENT" in args and "/RELAUNCH=1" in args
