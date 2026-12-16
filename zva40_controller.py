# ==============================================================================
# IMPORTS
# ==============================================================================

import sys
import os
import subprocess
import time
import csv
import pyvisa
import numpy as np

from datetime import datetime

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox,
    QSpinBox, QPushButton, QTextEdit,
    QMessageBox, QDoubleSpinBox,
    QGroupBox, QCheckBox,
    QProgressBar, QGridLayout,
    QTabWidget, QSplashScreen,
    QFileDialog
)

from PyQt5.QtCore import (
    QThread, pyqtSignal, Qt, QSize
)

from PyQt5.QtGui import (
    QFont, QPixmap, QColor, QIcon
)

import pyqtgraph as pg

# ==============================================================================
# RESOURCE PATH
# ==============================================================================

def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


# ==============================================================================
# TRADUÇÕES (mantidas, com adições para os novos botões)
# ==============================================================================
TR = {
    'pt': {
        'window_title': 'R&S ZVA40 Controller',
        'title': 'Rohde & Schwarz ZVA40',
        'tab_single': 'Medição Single',
        'tab_continuo': 'Medição Contínua',
        'btn_about': 'Sobre',
        'config_group': 'Configuração',
        'param_label': 'Parâmetro',
        'points_label': 'Pontos',
        'fstart_label': 'Freq Inicial (GHz)',
        'fstop_label': 'Freq Final (GHz)',
        'power_label': 'Potência (dBm)',
        'curve_label': 'Curve ID',
        'hold_check': 'Hold ON (manter curvas)',
        'btn_medir': '▶ Medir',
        'btn_salvar': '💾 Salvar CSV',
        'plot_title': 'Resposta em Frequência',
        'log_title': 'Log do Sistema',
        'cont_group': 'Medição Contínua',
        'cont_interval_label': 'Intervalo (s)',
        'btn_start_cont': '▶ START',
        'btn_stop_cont': '■ STOP',
        'btn_reset_zoom': 'Reset Zoom',
        'about_text': 'R&S ZVA40 Controller\nDesenvolvido por [Seu Nome]\n© 2025 Todos os direitos reservados.',
        'warning_no_curve_id': 'Insira um Curve ID.',
        'warning_freq_invalid': 'Freq inicial deve ser menor que final.',
        'warning_no_memory': 'Nenhuma medição disponível.',
        'warning_cont_running': 'Medição contínua já está em execução.',
        'info_csv_saved': 'CSV salvo com sucesso.',
        'connect_error': 'Falha ao conectar ao ZVA40:\n',
        'visa_error': 'Erro VISA',
        'error_title': 'Erro',
        'warning_title': 'Aviso',
        'info_title': 'Informação',
        'success_title': 'Sucesso',
        'log_connecting': 'Conectando ao ZVA40...',
        'log_configure': 'Configurando {param} | {pontos} pontos | {fstart}GHz → {fstop}GHz | {power} dBm',
        'log_single_sweep': 'Executando Single Sweep...',
        'log_extracting': 'Extraindo dados...',
        'log_done': 'Aquisição concluída.',
        'log_medicao_concluida': 'Medição concluída.',
        'log_continuous_connected': 'Conectado ao ZVA40.',
        'log_file_created': 'Arquivo criado: {filename}',
        'log_measurement': '[{timestamp}] {len} pontos capturados.',
        'log_finished': 'Finalizado: {filename}',
        'log_csv_saved': 'CSV salvo: {filename}',
        'splash_init': 'Inicializando sistema...',
        'splash_visa': 'Verificando NI-VISA...',
        'splash_ui': 'Carregando interface...',
        'log_param_changed': 'Parâmetro alterado para {param}. A correção pode ter sido desativada.',
        'dlg_save_csv': 'Salvar arquivo CSV',
        'dlg_cont_csv': 'Salvar arquivo de monitoramento',
    },
    'en': {
        'window_title': 'R&S ZVA40 Controller',
        'title': 'Rohde & Schwarz ZVA40',
        'tab_single': 'Single Measurement',
        'tab_continuo': 'Continuous Measurement',
        'btn_about': 'About',
        'config_group': 'Settings',
        'param_label': 'Parameter',
        'points_label': 'Points',
        'fstart_label': 'Start Freq (GHz)',
        'fstop_label': 'Stop Freq (GHz)',
        'power_label': 'Power (dBm)',
        'curve_label': 'Curve ID',
        'hold_check': 'Hold ON (keep traces)',
        'btn_medir': '▶ Measure',
        'btn_salvar': '💾 Save CSV',
        'plot_title': 'Frequency Response',
        'log_title': 'System Log',
        'cont_group': 'Continuous Measurement',
        'cont_interval_label': 'Interval (s)',
        'btn_start_cont': '▶ START',
        'btn_stop_cont': '■ STOP',
        'btn_reset_zoom': 'Reset Zoom',
        'about_text': 'R&S ZVA40 Controller\nDeveloped by [Your Name]\n© 2025 All rights reserved.',
        'warning_no_curve_id': 'Enter a Curve ID.',
        'warning_freq_invalid': 'Start frequency must be less than stop frequency.',
        'warning_no_memory': 'No measurement available.',
        'warning_cont_running': 'Continuous measurement already running.',
        'info_csv_saved': 'CSV saved successfully.',
        'connect_error': 'Failed to connect to ZVA40:\n',
        'visa_error': 'VISA Error',
        'error_title': 'Error',
        'warning_title': 'Warning',
        'info_title': 'Information',
        'success_title': 'Success',
        'log_connecting': 'Connecting to ZVA40...',
        'log_configure': 'Configuring {param} | {pontos} points | {fstart}GHz → {fstop}GHz | {power} dBm',
        'log_single_sweep': 'Running Single Sweep...',
        'log_extracting': 'Extracting data...',
        'log_done': 'Acquisition finished.',
        'log_medicao_concluida': 'Measurement completed.',
        'log_continuous_connected': 'Connected to ZVA40.',
        'log_file_created': 'File created: {filename}',
        'log_measurement': '[{timestamp}] {len} points captured.',
        'log_finished': 'Finished: {filename}',
        'log_csv_saved': 'CSV saved: {filename}',
        'splash_init': 'Initializing system...',
        'splash_visa': 'Checking NI-VISA...',
        'splash_ui': 'Loading interface...',
        'log_param_changed': 'Parameter changed to {param}. Correction may have been turned off.',
        'dlg_save_csv': 'Save CSV file',
        'dlg_cont_csv': 'Save monitoring file',
    }
}


# ==============================================================================
# GARANTE VISA
# ==============================================================================

def garantir_visa_instalado():
    try:
        rm = pyvisa.ResourceManager()
        rm.list_resources()
        return
    except:
        QMessageBox.information(
            None,
            "Instalando NI-VISA",
            "NI-VISA 17.6 será instalado agora."
        )
        if getattr(sys, 'frozen', False):
            base_path = sys._MEIPASS
        else:
            base_path = os.path.abspath(".")
        setup_path = os.path.join(
            base_path, "NI4882_1760f0", "setup.exe"
        )
        subprocess.run([setup_path])
        QMessageBox.information(
            None, "Concluído",
            "Reabra a aplicação após a instalação."
        )
        sys.exit()


# ==============================================================================
# THREAD SINGLE (recebe objeto vna, não abre/fecha)
# ==============================================================================

class ZVA40Worker(QThread):
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(list, np.ndarray)
    error_signal = pyqtSignal(str)

    def __init__(self, vna, param, num_points, freq_start_ghz, freq_stop_ghz, power_dbm, lang='pt'):
        super().__init__()
        self.vna = vna
        self.param = param
        self.num_points = num_points
        self.freq_start_ghz = freq_start_ghz
        self.freq_stop_ghz = freq_stop_ghz
        self.power_dbm = power_dbm
        self.lang = lang

    def tr(self, key, **kwargs):
        text = TR[self.lang].get(key, key)
        if kwargs:
            text = text.format(**kwargs)
        return text

    def run(self):
        try:
            self.log_signal.emit(
                self.tr('log_configure',
                        param=self.param, pontos=self.num_points,
                        fstart=self.freq_start_ghz, fstop=self.freq_stop_ghz,
                        power=self.power_dbm)
            )

            # Garante que exista um traço
            try:
                count = int(self.vna.query('CALC1:PAR:COUN?'))
            except:
                count = 0
            if count == 0:
                self.vna.write(f"CALC1:PAR:SDEF 'Trc1', '{self.param}'")
            else:
                self.vna.write("CALC1:PAR1:SEL")
                current_param = self.vna.query('CALC1:PAR1:MOD?').strip().strip("'")
                if current_param != self.param:
                    self.vna.write(f"CALC1:PAR1:MOD '{self.param}'")
                    self.log_signal.emit(self.tr('log_param_changed', param=self.param))

            self.vna.write(f'SENS1:FREQ:STAR {self.freq_start_ghz} GHz')
            self.vna.write(f'SENS1:FREQ:STOP {self.freq_stop_ghz} GHz')
            self.vna.write(f'SENS1:SWE:POIN {self.num_points}')
            self.vna.write(f'SOUR1:POW {self.power_dbm}')
            self.vna.write('FORM ASC')
            time.sleep(1)

            freq_raw = self.vna.query('CALC1:DATA:STIM?')
            freq_hz = np.array([float(x) for x in freq_raw.split(',')])

            self.log_signal.emit(self.tr('log_single_sweep'))
            self.vna.write('INIT1:CONT OFF')
            self.vna.write('INIT1:IMM')
            self.vna.query('*OPC?')

            self.log_signal.emit(self.tr('log_extracting'))
            dados_raw = self.vna.query('CALC1:DATA? FDAT')
            dados = np.array([float(x) for x in dados_raw.split(',')])

            self.log_signal.emit(self.tr('log_done'))
            self.finished_signal.emit(dados.tolist(), freq_hz)

        except Exception as e:
            self.error_signal.emit(str(e))


# ==============================================================================
# THREAD CONTÍNUA (recebe objeto vna, não abre/fecha)
# ==============================================================================

class ContinuousMeasurementWorker(QThread):
    log_signal = pyqtSignal(str)
    update_plot_signal = pyqtSignal(np.ndarray, np.ndarray)
    finished_signal = pyqtSignal(str)
    error_signal = pyqtSignal(str)

    def __init__(self, vna, filename, param, num_points, freq_start_ghz, freq_stop_ghz, power_dbm, interval_sec, lang='pt'):
        super().__init__()
        self.vna = vna
        self.running = True
        self.filename = filename
        self.param = param
        self.num_points = num_points
        self.freq_start_ghz = freq_start_ghz
        self.freq_stop_ghz = freq_stop_ghz
        self.power_dbm = power_dbm
        self.interval_sec = interval_sec
        self.lang = lang

    def tr(self, key, **kwargs):
        text = TR[self.lang].get(key, key)
        if kwargs:
            text = text.format(**kwargs)
        return text

    def stop(self):
        self.running = False

    def run(self):
        try:
            # Garante existência do traço
            try:
                count = int(self.vna.query('CALC1:PAR:COUN?'))
            except:
                count = 0
            if count == 0:
                self.vna.write(f"CALC1:PAR:SDEF 'Trc1', '{self.param}'")
            else:
                self.vna.write("CALC1:PAR1:SEL")
                current_param = self.vna.query('CALC1:PAR1:MOD?').strip().strip("'")
                if current_param != self.param:
                    self.vna.write(f"CALC1:PAR1:MOD '{self.param}'")
                    self.log_signal.emit(self.tr('log_param_changed', param=self.param))

            self.vna.write(f'SENS1:FREQ:STAR {self.freq_start_ghz} GHz')
            self.vna.write(f'SENS1:FREQ:STOP {self.freq_stop_ghz} GHz')
            self.vna.write(f'SENS1:SWE:POIN {self.num_points}')
            self.vna.write(f'SOUR1:POW {self.power_dbm}')
            self.vna.write('FORM ASC')
            self.vna.write('INIT1:CONT OFF')

            freq_raw = self.vna.query('CALC1:DATA:STIM?')
            freq_hz = np.array([float(x) for x in freq_raw.split(',')])

            header = ['Timestamp'] + [f'{f:.3f}' for f in freq_hz]

            if not self.filename.endswith('.csv'):
                self.filename += '.csv'

            with open(self.filename, mode='w', newline='') as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow(header)
                self.log_signal.emit(self.tr('log_file_created', filename=self.filename))

                while self.running:
                    t0 = time.time()

                    self.vna.write('INIT1:IMM')
                    self.vna.query('*OPC?')

                    dados_raw = self.vna.query('CALC1:DATA? FDAT')
                    dados = np.array([float(x) for x in dados_raw.split(',')])

                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                    row = [timestamp] + dados.tolist()
                    writer.writerow(row)
                    csvfile.flush()

                    self.log_signal.emit(self.tr('log_measurement', timestamp=timestamp, len=len(dados)))
                    self.update_plot_signal.emit(freq_hz / 1e9, dados)

                    elapsed = time.time() - t0
                    wait_time = self.interval_sec - elapsed
                    if wait_time > 0:
                        time.sleep(wait_time)

            self.finished_signal.emit(self.filename)

        except Exception as e:
            self.error_signal.emit(str(e))


# ==============================================================================
# GUI
# ==============================================================================

class ZVA40App(QWidget):
    def __init__(self):
        super().__init__()
        self.cores_curvas = [
            (0, 255, 180), (255, 180, 0), (0, 170, 255),
            (255, 80, 120), (180, 120, 255), (0, 255, 80), (255, 255, 255)
        ]
        self.indice_cor = 0
        self.vna = None
        self.lang = 'pt'
        self.initUI()
        self.retranslateUi()
        self.conectar_vna()

    def tr(self, key, **kwargs):
        text = TR[self.lang].get(key, key)
        if kwargs:
            text = text.format(**kwargs)
        return text

    def set_language(self, lang):
        self.lang = lang
        self.retranslateUi()

    def retranslateUi(self):
        _txt = TR[self.lang]
        self.setWindowTitle(_txt['window_title'])
        self.lbl_title.setText(_txt['title'])
        self.tabs.setTabText(0, _txt['tab_single'])
        self.tabs.setTabText(1, _txt['tab_continuo'])
        self.btn_about.setText(_txt['btn_about'])
        self.grp_config.setTitle(_txt['config_group'])
        self.lbl_param.setText(_txt['param_label'])
        self.lbl_pontos.setText(_txt['points_label'])
        self.lbl_fstart.setText(_txt['fstart_label'])
        self.lbl_fstop.setText(_txt['fstop_label'])
        self.lbl_power.setText(_txt['power_label'])
        self.lbl_curve.setText(_txt['curve_label'])
        self.checkbox_hold.setText(_txt['hold_check'])
        self.btn_medir.setText(_txt['btn_medir'])
        self.btn_salvar.setText(_txt['btn_salvar'])
        self.plot_widget.setTitle(_txt['plot_title'])
        self.grp_log.setTitle(_txt['log_title'])
        self.grp_cont.setTitle(_txt['cont_group'])
        self.lbl_interval.setText(_txt['cont_interval_label'])
        self.btn_start_cont.setText(_txt['btn_start_cont'])
        self.btn_stop_cont.setText(_txt['btn_stop_cont'])
        self.btn_reset_zoom_single.setText(_txt['btn_reset_zoom'])
        self.btn_reset_zoom_cont.setText(_txt['btn_reset_zoom'])

    # =====================================================================
    # CONEXÃO PERSISTENTE
    # =====================================================================
    def conectar_vna(self):
        try:
            rm = pyvisa.ResourceManager()
            self.vna = rm.open_resource('GPIB0::20::INSTR')
            self.vna.write_termination = '\n'
            self.vna.read_termination = '\n'
            self.vna.timeout = 30000
            self.log("Conectado ao ZVA40.")
        except Exception as e:
            QMessageBox.critical(self, self.tr('error_title'), self.tr('connect_error') + str(e))

    def closeEvent(self, event):
        if self.vna:
            try:
                self.vna.close()
            except:
                pass
        event.accept()

    # ==========================================================================
    # INTERFACE
    # ==========================================================================
    def initUI(self):
        self.setWindowIcon(QIcon(resource_path("assets/icon.ico")))
        self.resize(1400, 900)

        self.setStyleSheet("""
            QWidget { background-color: #1e1e1e; color: #f0f0f0; font-size: 16px; }
            QLabel { font-size: 16px; font-weight: bold; }
            QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
                background-color: #2d2d2d; border: 1px solid #555; border-radius: 6px;
                padding: 4px; min-height: 24px; font-size: 15px;
            }
            QPushButton { border-radius: 8px; padding: 6px 12px; font-size: 15px; font-weight: bold; min-height: 28px; }
            QTextEdit { background-color: #121212; border: 1px solid #444; font-family: Consolas; font-size: 15px; }
            QGroupBox { border: 1px solid #444; border-radius: 12px; margin-top: 12px; font-weight: bold; padding: 12px; font-size: 16px; }
            QGroupBox:title { subcontrol-origin: margin; left: 12px; padding: 0 6px 0 6px; }
            QCheckBox { font-size: 16px; font-weight: bold; spacing: 10px; }
            QProgressBar { border: 1px solid #555; border-radius: 8px; text-align: center; background-color: #2d2d2d; height: 18px; font-size: 14px; margin-top: 4px; margin-bottom: 4px; }
            QProgressBar::chunk { background-color: #00c853; border-radius: 8px; }
            QTabWidget::pane { border: 1px solid #444; background: #1e1e1e; }
            QTabBar::tab {
                background: #3a3a3a; color: #cccccc; padding: 10px 20px;
                min-width: 250px; border-top-left-radius: 8px; border-top-right-radius: 8px; font-weight: bold;
            }
            QTabBar::tab:selected { background: #1565c0; color: #ffffff; }
        """)

        main_layout = QVBoxLayout()

        # Barra superior
        top_layout = QHBoxLayout()
        self.lbl_title = QLabel()
        self.lbl_title.setFont(QFont("Segoe UI", 24, QFont.Bold))
        top_layout.addWidget(self.lbl_title)
        top_layout.addStretch()

        self.btn_pt = QPushButton()
        self.btn_pt.setIcon(QIcon(resource_path("assets/brasil.png")))
        self.btn_pt.setIconSize(QSize(40, 40))
        self.btn_pt.setFixedSize(48, 48)
        self.btn_pt.setToolTip("Português")
        self.btn_pt.setStyleSheet("QPushButton { background-color: transparent; border: none; } QPushButton:hover { background-color: #333333; border-radius: 6px; }")
        self.btn_pt.clicked.connect(lambda: self.set_language('pt'))
        top_layout.addWidget(self.btn_pt)

        self.btn_en = QPushButton()
        self.btn_en.setIcon(QIcon(resource_path("assets/uk.png")))
        self.btn_en.setIconSize(QSize(32, 32))
        self.btn_en.setFixedSize(48, 48)
        self.btn_en.setToolTip("English")
        self.btn_en.setStyleSheet("QPushButton { background-color: transparent; border: none; } QPushButton:hover { background-color: #333333; border-radius: 6px; }")
        self.btn_en.clicked.connect(lambda: self.set_language('en'))
        top_layout.addWidget(self.btn_en)

        self.btn_about = QPushButton()
        self.btn_about.setStyleSheet("QPushButton { background-color: #4a148c; color: white; } QPushButton:hover { background-color: #7b1fa2; }")
        self.btn_about.clicked.connect(self.show_about)
        top_layout.addWidget(self.btn_about)
        main_layout.addLayout(top_layout)

        # Abas
        self.tabs = QTabWidget()
        self.tab_single = QWidget()
        self.tab_continuo = QWidget()
        self.tabs.addTab(self.tab_single, "")
        self.tabs.addTab(self.tab_continuo, "")
        main_layout.addWidget(self.tabs)

        self.criar_tab_single()
        self.criar_tab_continuo()
        self.setLayout(main_layout)

    def show_about(self):
        QMessageBox.information(self, self.tr('btn_about'), self.tr('about_text'))

    # ==========================================================================
    # TAB SINGLE
    # ==========================================================================
    def criar_tab_single(self):
        layout = QVBoxLayout()

        self.grp_config = QGroupBox()
        grid = QGridLayout()
        grid.setHorizontalSpacing(15)
        grid.setVerticalSpacing(18)

        self.lbl_param = QLabel()
        self.combo_param = QComboBox()
        self.combo_param.addItems(['S11', 'S21'])
        grid.addWidget(self.lbl_param, 1, 0)
        grid.addWidget(self.combo_param, 1, 1)

        self.lbl_pontos = QLabel()
        self.spin_pontos = QSpinBox()
        self.spin_pontos.setRange(2, 100001)
        self.spin_pontos.setValue(1001)
        grid.addWidget(self.lbl_pontos, 1, 2)
        grid.addWidget(self.spin_pontos, 1, 3)

        self.lbl_fstart = QLabel()
        self.spin_freq_start = QDoubleSpinBox()
        self.spin_freq_start.setRange(0.01, 40)
        self.spin_freq_start.setDecimals(3)
        self.spin_freq_start.setValue(1.0)
        grid.addWidget(self.lbl_fstart, 2, 0)
        grid.addWidget(self.spin_freq_start, 2, 1)

        self.lbl_fstop = QLabel()
        self.spin_freq_stop = QDoubleSpinBox()
        self.spin_freq_stop.setRange(0.01, 40)
        self.spin_freq_stop.setDecimals(3)
        self.spin_freq_stop.setValue(4.0)
        grid.addWidget(self.lbl_fstop, 2, 2)
        grid.addWidget(self.spin_freq_stop, 2, 3)

        self.lbl_power = QLabel()
        self.spin_power = QDoubleSpinBox()
        self.spin_power.setRange(-100, 20)
        self.spin_power.setValue(0.0)                # potência padrão = 0 dBm
        grid.addWidget(self.lbl_power, 3, 0)
        grid.addWidget(self.spin_power, 3, 1)

        self.lbl_curve = QLabel()
        self.input_curve = QLineEdit('Traco_01')
        grid.addWidget(self.lbl_curve, 4, 0)
        grid.addWidget(self.input_curve, 4, 1, 1, 3)

        self.checkbox_hold = QCheckBox()
        self.checkbox_hold.setChecked(False)
        grid.addWidget(self.checkbox_hold, 4, 4)

        self.btn_medir = QPushButton()
        self.btn_medir.setStyleSheet("QPushButton { background-color: #2e7d32; color: white; } QPushButton:hover { background-color: #388e3c; }")
        self.btn_medir.clicked.connect(self.iniciar_medicao)

        self.btn_salvar = QPushButton()
        self.btn_salvar.setStyleSheet("QPushButton { background-color: #1565c0; color: white; } QPushButton:hover { background-color: #1976d2; }")
        self.btn_salvar.clicked.connect(self.salvar_csv_manual)

        botoes_layout = QVBoxLayout()
        botoes_layout.addWidget(self.btn_medir)
        botoes_layout.addWidget(self.btn_salvar)
        grid.addLayout(botoes_layout, 4, 5)

        self.grp_config.setLayout(grid)
        layout.addWidget(self.grp_config)

        # Plot + botão Reset Zoom
        plot_container = QVBoxLayout()
        pg.setConfigOptions(antialias=True)
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground('#111111')
        self.plot_widget.showGrid(x=True, y=True, alpha=0.25)
        self.plot_widget.setLabel('left', 'Magnitude (dB)', **{'color': '#FFFFFF', 'font-size': '16pt'})
        self.plot_widget.setLabel('bottom', 'Frequência (GHz)', **{'color': '#FFFFFF', 'font-size': '16pt'})
        self.plot_widget.setTitle("")
        axis_left = self.plot_widget.getAxis("left")
        axis_bottom = self.plot_widget.getAxis("bottom")
        axis_left.setTextPen('w')
        axis_bottom.setTextPen('w')
        axis_left.setTickFont(QFont("Segoe UI", 11))
        axis_bottom.setTickFont(QFont("Segoe UI", 11))
        self.legend = self.plot_widget.addLegend(offset=(-20, -20))
        self.plot_widget.setMinimumHeight(420)
        plot_container.addWidget(self.plot_widget)

        self.btn_reset_zoom_single = QPushButton()
        self.btn_reset_zoom_single.setStyleSheet("QPushButton { background-color: #333; color: white; } QPushButton:hover { background-color: #555; }")
        self.btn_reset_zoom_single.clicked.connect(self.plot_widget.autoRange)
        plot_container.addWidget(self.btn_reset_zoom_single)

        layout.addLayout(plot_container, stretch=5)

        # Log
        self.grp_log = QGroupBox()
        log_layout = QVBoxLayout()
        self.area_log = QTextEdit()
        self.area_log.setReadOnly(True)
        log_layout.addWidget(self.area_log)
        self.grp_log.setLayout(log_layout)
        layout.addWidget(self.grp_log, stretch=2)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.tab_single.setLayout(layout)

    # ==========================================================================
    # TAB CONTÍNUA
    # ==========================================================================
    def criar_tab_continuo(self):
        layout = QVBoxLayout()

        self.grp_cont = QGroupBox()
        grid = QGridLayout()
        grid.setHorizontalSpacing(15)
        grid.setVerticalSpacing(18)

        self.lbl_interval = QLabel()
        self.spin_interval = QDoubleSpinBox()
        self.spin_interval.setRange(0.1, 3600)
        self.spin_interval.setValue(1.0)
        grid.addWidget(self.lbl_interval, 1, 0)
        grid.addWidget(self.spin_interval, 1, 1)

        self.btn_start_cont = QPushButton()
        self.btn_stop_cont = QPushButton()
        self.btn_start_cont.setStyleSheet("QPushButton { background-color: #2e7d32; color: white; } QPushButton:hover { background-color: #388e3c; }")
        self.btn_stop_cont.setStyleSheet("QPushButton { background-color: #c62828; color: white; } QPushButton:hover { background-color: #d32f2f; }")
        self.btn_stop_cont.setEnabled(False)

        grid.addWidget(self.btn_start_cont, 2, 2)
        grid.addWidget(self.btn_stop_cont, 2, 3)

        self.grp_cont.setLayout(grid)
        layout.addWidget(self.grp_cont)

        # Plot contínuo + Reset Zoom
        plot_cont_container = QVBoxLayout()
        self.plot_cont = pg.PlotWidget()
        self.plot_cont.setBackground('#111111')
        self.plot_cont.showGrid(x=True, y=True, alpha=0.25)
        self.plot_cont.setLabel('bottom', 'Frequência (GHz)')
        self.plot_cont.setLabel('left', 'Magnitude')
        plot_cont_container.addWidget(self.plot_cont)

        self.btn_reset_zoom_cont = QPushButton()
        self.btn_reset_zoom_cont.setStyleSheet("QPushButton { background-color: #333; color: white; } QPushButton:hover { background-color: #555; }")
        self.btn_reset_zoom_cont.clicked.connect(self.plot_cont.autoRange)
        plot_cont_container.addWidget(self.btn_reset_zoom_cont)

        layout.addLayout(plot_cont_container, stretch=4)

        self.log_cont = QTextEdit()
        self.log_cont.setReadOnly(True)
        layout.addWidget(self.log_cont, stretch=2)

        self.btn_start_cont.clicked.connect(self.iniciar_continua)
        self.btn_stop_cont.clicked.connect(self.parar_continua)

        self.tab_continuo.setLayout(layout)

    def log(self, text):
        self.area_log.append(text)

    # ==========================================================================
    # MEDIÇÃO SINGLE
    # ==========================================================================
    def iniciar_medicao(self):
        if not self.vna:
            QMessageBox.critical(self, self.tr('error_title'), "VNA não conectado.")
            return
        if not self.checkbox_hold.isChecked():
            self.plot_widget.clear()
            try:
                self.legend.scene().removeItem(self.legend)
            except:
                pass
            self.legend = self.plot_widget.addLegend(offset=(-20, -20))

        self.btn_medir.setEnabled(False)
        self.btn_salvar.setEnabled(False)
        self.progress_bar.setVisible(True)
        QApplication.processEvents()

        param = self.combo_param.currentText()
        pontos = self.spin_pontos.value()
        fstart = self.spin_freq_start.value()
        fstop = self.spin_freq_stop.value()
        power = self.spin_power.value()

        self.worker = ZVA40Worker(self.vna, param, pontos, fstart, fstop, power, self.lang)
        self.worker.log_signal.connect(self.log)
        self.worker.error_signal.connect(self.erro_medicao)
        self.worker.finished_signal.connect(self.medicao_concluida)
        self.worker.start()

    def erro_medicao(self, err):
        QMessageBox.critical(self, self.tr('error_title'), err)
        self.log(f"ERRO: {err}")
        self.restaurar_botoes()

    def medicao_concluida(self, dados, freq_hz):
        dados = np.array(dados)
        freq_ghz = freq_hz / 1e9

        cor = self.cores_curvas[self.indice_cor % len(self.cores_curvas)]
        self.indice_cor += 1
        pen = pg.mkPen(color=cor, width=3)
        self.plot_widget.plot(freq_ghz, dados, pen=pen, name=self.input_curve.text())

        self.ultimo_freq = freq_hz
        self.ultimo_dados = dados
        self.log(self.tr('log_medicao_concluida'))
        self.restaurar_botoes()

    def restaurar_botoes(self):
        self.btn_medir.setEnabled(True)
        self.btn_salvar.setEnabled(True)
        self.progress_bar.setVisible(False)

    def salvar_csv_manual(self):
        if not hasattr(self, 'ultimo_freq'):
            QMessageBox.information(self, self.tr('warning_title'), self.tr('warning_no_memory'))
            return

        filename, _ = QFileDialog.getSaveFileName(
            self, self.tr('dlg_save_csv'), "Medicoes_ZVA40.csv",
            "CSV Files (*.csv)", options=QFileDialog.Options()
        )
        if not filename:
            return
        if not filename.lower().endswith('.csv'):
            filename += '.csv'

        try:
            with open(filename, mode='w', newline='') as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow(['Frequency_Hz', 'Magnitude'])
                for f, d in zip(self.ultimo_freq, self.ultimo_dados):
                    writer.writerow([f, d])
            self.log(self.tr('log_csv_saved', filename=filename))
        except Exception as e:
            QMessageBox.critical(self, self.tr('error_title'), str(e))

    # ==========================================================================
    # MEDIÇÃO CONTÍNUA
    # ==========================================================================
    def iniciar_continua(self):
        if not self.vna:
            QMessageBox.critical(self, self.tr('error_title'), "VNA não conectado.")
            return

        filename, _ = QFileDialog.getSaveFileName(
            self, self.tr('dlg_cont_csv'), "monitoramento.csv",
            "CSV Files (*.csv)", options=QFileDialog.Options()
        )
        if not filename:
            return
        if not filename.lower().endswith('.csv'):
            filename += '.csv'

        self.plot_cont.clear()

        param = self.combo_param.currentText()
        pontos = self.spin_pontos.value()
        fstart = self.spin_freq_start.value()
        fstop = self.spin_freq_stop.value()
        power = self.spin_power.value()
        interval = self.spin_interval.value()

        self.cont_worker = ContinuousMeasurementWorker(
            self.vna, filename, param, pontos, fstart, fstop, power, interval, self.lang
        )
        self.cont_worker.log_signal.connect(self.log_cont.append)
        self.cont_worker.update_plot_signal.connect(self.atualizar_plot_cont)
        self.cont_worker.error_signal.connect(
            lambda e: QMessageBox.critical(self, self.tr('error_title'), e)
        )
        self.cont_worker.finished_signal.connect(
            lambda f: self.log_cont.append(self.tr('log_finished', filename=f))
        )
        self.cont_worker.start()

        self.btn_start_cont.setEnabled(False)
        self.btn_stop_cont.setEnabled(True)

    def parar_continua(self):
        self.cont_worker.stop()
        self.btn_start_cont.setEnabled(True)
        self.btn_stop_cont.setEnabled(False)

    def atualizar_plot_cont(self, freq_ghz, dados):
        self.plot_cont.clear()
        self.plot_cont.plot(freq_ghz, dados, pen=pg.mkPen(width=3))


# ==============================================================================
# MAIN
# ==============================================================================
if __name__ == '__main__':
    app = QApplication(sys.argv)

    splash_path = resource_path("assets/splash_ZVA40.png")
    splash_pix = QPixmap(splash_path)
    splash = QSplashScreen(splash_pix, Qt.WindowStaysOnTopHint)
    splash.show()

    splash.showMessage("Inicializando sistema...", Qt.AlignBottom | Qt.AlignCenter, QColor("white"))
    app.processEvents()
    time.sleep(1.5)

    splash.showMessage("Verificando NI-VISA...", Qt.AlignBottom | Qt.AlignCenter, QColor("white"))
    app.processEvents()
    garantir_visa_instalado()

    splash.showMessage("Carregando interface...", Qt.AlignBottom | Qt.AlignCenter, QColor("white"))
    app.processEvents()

    janela = ZVA40App()
    janela.showMaximized()
    app.processEvents()

    time.sleep(2)
    app.processEvents()
    splash.finish(janela)

    sys.exit(app.exec_())