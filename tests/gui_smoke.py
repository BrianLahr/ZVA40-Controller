"""Teste de fumaça da interface com o simulador. Gera capturas de tela.

Uso:  .venv\\Scripts\\python.exe tests\\gui_smoke.py <pasta_saida>
"""

import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import zva40ctl  # noqa: E402,F401
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "smoke_out")
os.makedirs(out, exist_ok=True)

# Captura de uma caixa de erro real (antes de trocar os diálogos por respostas automáticas).
_real_qmb = QMessageBox
dialogs = []
QMessageBox.information = staticmethod(lambda *a, **k: dialogs.append(("info", a[2] if len(a) > 2 else "")))
QMessageBox.critical = staticmethod(lambda *a, **k: dialogs.append(("critical", a[2] if len(a) > 2 else "")))
QMessageBox.warning = staticmethod(lambda *a, **k: (dialogs.append(("warning", a[2])), QMessageBox.Yes)[1])
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)

# canal de atualização falso com uma versão "mais nova"
import hashlib, json  # noqa: E402
feed = os.path.join(out, "feed")
os.makedirs(feed, exist_ok=True)
payload = b"fake installer"
open(os.path.join(feed, "ZVA40_Controller_Setup_99.0.0.exe"), "wb").write(payload)
json.dump({"version": "99.0.0", "installer": "ZVA40_Controller_Setup_99.0.0.exe",
           "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload),
           "notes": "teste"}, open(os.path.join(feed, "latest.json"), "w"))
os.environ["ZVA40_UPDATE_FEED"] = feed

app = QApplication(sys.argv)
app.setStyle("Fusion")
from zva40ctl.driver.simulator import SimulatedZVA40  # noqa: E402
from zva40ctl.gui import theme  # noqa: E402
from zva40ctl.gui.main_window import MainWindow  # noqa: E402

theme.apply(app)
_box = _real_qmb(_real_qmb.Critical, "Erro", "Falha ao conectar em GPIB0::20::INSTR:\nTexto de exemplo para conferir o contraste.", _real_qmb.Ok)
_box.show()
app.processEvents()
_box.grab().save(os.path.join(out, "00_caixa_de_erro.png"))
_box.close()
settings = QSettings(os.path.join(out, "settings.ini"), QSettings.IniFormat)
settings.clear()
win = MainWindow(settings)
win.resize(1500, 920)
win.show()
win.worker.simulator = SimulatedZVA40(step_after_s=8.0)


def pump(seconds, until=None):
    t = time.time() + seconds
    while time.time() < t:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.02)
    return False


def shot(name):
    pump(0.3)
    win.grab().save(os.path.join(out, name))


assert pump(10, lambda: win.update_banner.isVisible()), "aviso de atualização não apareceu"
shot("01_inicio.png")
win.combo_addr.setCurrentText("SIM::ZVA40")
win.toggle_connection()
assert pump(10, lambda: win.is_connected), "não conectou"
shot("02_conectado.png")

# medição única com os ajustes do VNA
win.edit_label.setText("ar_01")
win.measure_single()
assert pump(10, lambda: len(win.spectrum.curves) == 1), "medição única falhou"
win.chk_hold.setChecked(True)
win.measure_single()
assert pump(10, lambda: len(win.spectrum.curves) == 2)
assert win.edit_label.text() == "ar_03", win.edit_label.text()
shot("03_medicao_unica.png")

# aplicar ajustes diferentes da calibração -> aviso
win.chk_use_vna.setChecked(False)
win.spin_start.setValue(2.2)
win.spin_stop.setValue(2.7)
win.spin_points.setValue(501)
win.measure_single()
assert pump(10, lambda: len(win.spectrum.curves) == 3)
assert any(d[0] == "warning" for d in dialogs), dialogs
assert win.cal.status == "interpolated", win.cal
shot("04_aviso_calibracao.png")

# contínua com intervalo adaptativo
win.spin_interval.setValue(3)
win.spin_fast.setValue(1)
win.spin_df.setValue(1.0)
win.spin_calm.setValue(3)
win.combo_temp.setCurrentIndex(1)
win.spin_temp.setValue(4.2)
win.edit_folder.setText(os.path.join(out, "dados"))
win.edit_session.setText("teste gelo")
win.toggle_continuous()
assert pump(10, lambda: win.n_sweeps >= 2), "contínua não começou"
win.edit_event.setText("gelo começou")
win.mark_event()
win.spin_temp.setValue(3.6)
pump(14)
assert win.measure_single is not None and not win.btn_measure.isEnabled()
shot("05_evolucao.png")
sb = win.side_scroll.verticalScrollBar()
sb.setValue(sb.maximum())
shot("05b_barra_lateral_fim.png")
sb.setValue(0)
win.tabs.setCurrentWidget(win.mapview)
shot("06_mapa.png")
win.tabs.setCurrentWidget(win.spectrum)
shot("07_espectro_ao_vivo.png")
n = win.n_sweeps
win.toggle_continuous()
assert pump(10, lambda: not win.is_continuous), "não parou"
win.set_language("en")
shot("08_ingles.png")
print("sweeps:", n, "pasta:", win.session_folder)
first_folder = win.session_folder

# temperatura lida sozinha do Arduino (simulado)
win.set_language("pt")
win.combo_temp.setCurrentIndex(2)
assert not win.btn_cont.isEnabled(), "deveria exigir a porta da temperatura conectada"
win.combo_port.setCurrentText("SIM")
win.btn_temp_port.click()
assert pump(10, lambda: win.temp_monitor.current() is not None), "Arduino simulado não respondeu"
pump(1.5)
assert win.badge_temp.isVisible() and "°C" in win.badge_temp.text(), win.badge_temp.text()
assert "meta" in win.lbl_temp_live.text(), win.lbl_temp_live.text()
assert win.btn_cont.isEnabled()
win.edit_session.setText("teste arduino")
win.toggle_continuous()
assert pump(10, lambda: win.n_sweeps >= 2), "contínua com Arduino não começou"
assert not win.btn_temp_port.isEnabled(), "porta não pode ser desligada durante a sessão"
pump(6)
win.tabs.setCurrentWidget(win.evolution)
shot("09_evolucao_arduino.png")
sb.setValue(sb.maximum())
shot("09b_barra_lateral_arduino.png")
sb.setValue(0)
# visualizador aberto com a sessão ainda sendo gravada
assert win.btn_review.isEnabled()
win.btn_review.click()
pump(1)
viewer = win.viewer
assert viewer is not None and viewer.s is not None, "visualizador não abriu a sessão em andamento"
assert not viewer.s.finished and viewer.s.n >= 2
n_live = viewer.s.n
win.toggle_continuous()
assert pump(10, lambda: not win.is_continuous), "não parou"
import csv  # noqa: E402
rows = list(csv.DictReader(open(os.path.join(win.session_folder, "temperature.csv"), encoding="utf-8")))
feats = list(csv.DictReader(open(os.path.join(win.session_folder, "features.csv"), encoding="utf-8")))
assert len(rows) >= 5 and rows[0]["setpoint_C"] == "-20.00", rows[:2]
assert all(f["temperature_C"] for f in feats), feats
print("temperature.csv:", len(rows), "linhas; features com temperatura:", len(feats))
win.btn_temp_port.click()
assert not win.temp_monitor.running

# visualizador de sessões
viewer.reload()
assert viewer.s.finished and viewer.s.n == len(feats) >= n_live, (viewer.s.n, len(feats), n_live)
assert viewer.s.temperature_log is not None
viewer.resize(1500, 900)
pump(0.5)
viewer.grab().save(os.path.join(out, "10_visualizador_arduino.png"))
from zva40ctl.storage.demo import make_demo_session  # noqa: E402
demo = make_demo_session(win.edit_folder.text(), minutes=30, points=1001, name="exemplo gelo")
viewer.refresh_sessions()
assert viewer.combo_sessions.findData(demo) >= 0, "sessão de exemplo não apareceu na lista"
assert viewer.open_session(demo)
segs = viewer.s.fast_segments()
assert segs and viewer.list_fast.count() == len(segs)
assert viewer.list_events.count() == 3
viewer.combo_scope.setCurrentIndex(1)  # só trechos rápidos
viewer.zoom_resonance()
viewer.combo_speed.setCurrentIndex(4)
viewer.play()
pump(1.5)
assert viewer.timer.isActive() and viewer.s.is_fast(viewer.i), "animação não está nos trechos rápidos"
viewer.pause()
a, b = max(segs, key=lambda ab: ab[1] - ab[0])
viewer.set_index((a + b) // 2)
viewer.tabs.setCurrentIndex(0)
pump(0.5)
viewer.grab().save(os.path.join(out, "10b_visualizador_rapidos.png"))
viewer.tabs.setCurrentIndex(1)
pump(0.5)
viewer.grab().save(os.path.join(out, "10c_visualizador_mapa.png"))
gif = os.path.join(out, "11_animacao_trechos_rapidos.gif")
fast = [i for i in range(viewer.s.n) if viewer.s.is_fast(i)]
viewer.render_gif(gif, fast, 8, 800, True)
from PIL import Image  # noqa: E402
with Image.open(gif) as im:
    assert im.n_frames == len(fast), (im.n_frames, len(fast))
print("GIF:", len(fast), "quadros,", round(os.path.getsize(gif) / 1e6, 2), "MB")
viewer.sweep_csv_path = os.path.join(out, "sweep.csv")
viewer.s.sweep_csv(viewer.i, viewer.sweep_csv_path)
win.set_language("en")
pump(0.5)
viewer.grab().save(os.path.join(out, "10d_visualizador_ingles.png"))
viewer.close()
pump(0.5)
assert win.viewer is None, "referência ao visualizador fechado ficou na janela principal"
win.set_language("pt")  # não pode chamar widgets do visualizador já fechado
print("dialogs:", [(d[0], str(d[1])[:60]) for d in dialogs])
win.close()
pump(2)
print("OK")
