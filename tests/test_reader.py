"""Leitura de sessões gravadas (base do visualizador)."""

import csv
import os
from datetime import datetime, timedelta

import numpy as np
import pytest

from zva40ctl.acquisition.features import find_extremum
from zva40ctl.models import SweepResult, to_db
from zva40ctl.storage.demo import make_demo_session
from zva40ctl.storage.reader import SessionError, list_sessions, load_session
from zva40ctl.storage.writer import SessionWriter


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    base = tmp_path_factory.mktemp("sess")
    return make_demo_session(str(base), minutes=20, normal_s=15, fast_s=5, points=301)


def test_load_demo(demo):
    s = load_session(demo)
    with open(os.path.join(demo, "features.csv"), encoding="utf-8") as f:
        n_rows = sum(1 for _ in f) - 1
    assert s.n == n_rows > 50
    assert s.params == ["S11", "S21"]
    assert s.finished and s.truncated_rows == 0
    assert np.all(np.diff(s.t) > 0)
    f, y = s.curve(3, "S21")
    assert f.size == y.size == 301
    _, ph = s.curve(3, "S21", phase=True)
    assert ph.size == 301 and np.nanmax(np.abs(ph)) <= 180.0001
    # ressonância gravada bate com a curva relida
    ex = find_extremum(f, y.astype(float), "min")
    assert abs(ex.freq_hz - s.features["S21"].freq_hz[3]) < 2 * (f[1] - f[0])


def test_fast_segments_match_mode(demo):
    s = load_session(demo)
    segs = s.fast_segments()
    assert segs, "a sessão de exemplo deve ter modo rápido"
    flagged = {i for a, b in segs for i in range(a, b + 1)}
    assert flagged == {i for i in range(s.n) if s.is_fast(i)}
    # no modo rápido o intervalo entre sweeps é menor
    a, b = max(segs, key=lambda ab: ab[1] - ab[0])
    if b > a:
        assert np.median(np.diff(s.t[a:b + 1])) < np.median(np.diff(s.t))


def test_temperature_events_and_lookup(demo):
    s = load_session(demo)
    assert s.temperature_log is not None and s.temperature_log.t.size > 1000
    assert s.temperature_log.sensor_errors > 0
    assert [e[2] for e in s.events][:2] == ["água chegou a 0 °C", "gelo formado"]
    assert s.nearest(s.t[10] + 0.1) == 10
    assert s.nearest(s.t[0] - 1e6) == 0 and s.nearest(s.t[-1] + 1e6) == s.n - 1
    lo, hi = s.value_range(["S11", "S21"])
    assert lo < hi
    assert "Iniciando" in s.log_text or s.log_text == ""


def test_sweep_csv(demo, tmp_path):
    s = load_session(demo)
    out = tmp_path / "sweep.csv"
    s.sweep_csv(5, str(out))
    rows = list(csv.reader(open(out, encoding="utf-8")))
    assert rows[1] == ["frequency_Hz", "S11_dB", "S11_deg", "S21_dB", "S21_deg"]
    assert len(rows) == 2 + 301


def test_session_in_progress_with_cut_line(tmp_path):
    folder = make_demo_session(str(tmp_path), minutes=3, points=101, finished=False,
                               temperature_log=False)
    with open(os.path.join(folder, "S21_dB.csv"), "a", encoding="utf-8") as f:
        f.write("2030-01-01T00:00:00.000,1.0,3.0,-1.0,-2.0")  # sem \n: escrita interrompida
    with open(os.path.join(folder, "features.csv"), "a", encoding="utf-8") as f:
        f.write("2030-01-01T00:00:00.000,1.0,99,norm")
    s = load_session(folder)
    assert not s.finished
    assert s.truncated_rows == 1
    assert s.temperature_log is None
    assert all(s.curve(i, "S21") is not None for i in range(s.n))


def test_without_features_csv(tmp_path):
    folder = make_demo_session(str(tmp_path), minutes=2, points=51, temperature_log=False)
    ref = load_session(folder).n
    os.remove(os.path.join(folder, "features.csv"))
    s = load_session(folder)
    assert s.n == ref and set(s.mode) == {"normal"}
    assert np.isnan(s.features["S21"].freq_hz).all()


def test_rollover_parts(tmp_path):
    t0 = datetime(2026, 12, 16, 10, 0, 0)
    f1, f2 = np.linspace(1e9, 2e9, 11), np.linspace(1e9, 3e9, 21)
    w = SessionWriter(str(tmp_path), "partes", ("S21",), f1, {})
    for k in range(6):
        f = f1 if k < 3 else f2
        if k == 3:
            w.rollover(f2)
        z = np.full(f.size, 0.5 + 0j)
        w.write_sweep(SweepResult(t0 + timedelta(seconds=k), float(k), f, {"S21": z}, k + 1,
                                  features={"S21": find_extremum(f, to_db(z))}, mode="normal"))
    w.close()
    s = load_session(w.folder)
    assert s.n == 6 and len(s.parts) == 2
    assert s.curve(0, "S21")[0].size == 11 and s.curve(5, "S21")[0].size == 21
    assert s.part_of(2) == 0 and s.part_of(3) == 1
    assert s.curve(0, "S11") is None


def test_not_a_session(tmp_path):
    (tmp_path / "x.txt").write_text("oi")
    with pytest.raises(SessionError):
        load_session(str(tmp_path))
    with pytest.raises(SessionError):
        load_session(str(tmp_path / "nao_existe"))


def test_list_sessions(tmp_path):
    a = make_demo_session(str(tmp_path), minutes=1, points=21, name="a",
                          temperature_log=False)
    os.makedirs(tmp_path / "outra_coisa")
    assert list_sessions(str(tmp_path)) == [a]
    assert list_sessions(str(tmp_path / "nao_existe")) == []
