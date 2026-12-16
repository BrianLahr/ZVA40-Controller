import sys
import time
import csv
import pyvisa
import numpy as np

from datetime import datetime

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox, QSpinBox,
    QPushButton, QTextEdit, QMessageBox,
    QDoubleSpinBox, QGroupBox, QCheckBox,
    QProgressBar, QGridLayout, QTabWidget
)

from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtGui import QFont

import pyqtgraph as pg


# ==============================================================================
# THREAD MEDIÇÃO SINGLE
# ==============================================================================

class ZVA40Worker(QThread):

    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(list, np.ndarray)
    error_signal = pyqtSignal(str)

    def __init__(
            self,
            param,
            num_points,
            freq_start_ghz,
            freq_stop_ghz,
            power_dbm
        ):

        super().__init__()

        self.param = param
        self.num_points = num_points
        self.freq_start_ghz = freq_start_ghz
        self.freq_stop_ghz = freq_stop_ghz
        self.power_dbm = power_dbm

        self.vna_address = 'GPIB0::20::INSTR'

    def run(self):

        rm = pyvisa.ResourceManager()
        vna = None

        try:

            self.log_signal.emit("Conectando ao ZVA40...")

            vna = rm.open_resource(self.vna_address)

            vna.write_termination = '\n'
            vna.read_termination = '\n'

            vna.timeout = 30000

            # ==========================================================
            # RESET
            # ==========================================================

            vna.write('*RST')
            time.sleep(2)

            # ==========================================================
            # CONFIGURAÇÃO
            # ==========================================================

            self.log_signal.emit(
                f"Configurando {self.param} | "
                f"{self.num_points} pontos | "
                f"{self.freq_start_ghz}GHz → "
                f"{self.freq_stop_ghz}GHz | "
                f"{self.power_dbm} dBm"
            )

            vna.write(
                f"CALC1:PAR:SDEF 'Trc1', '{self.param}'"
            )

            vna.write(
                f'SENS1:FREQ:STAR {self.freq_start_ghz} GHz'
            )

            vna.write(
                f'SENS1:FREQ:STOP {self.freq_stop_ghz} GHz'
            )

            vna.write(
                f'SENS1:SWE:POIN {self.num_points}'
            )

            vna.write(
                f'SOUR1:POW {self.power_dbm}'
            )

            vna.write('FORM ASC')

            time.sleep(1)

            # ==========================================================
            # OBTÉM FREQUÊNCIAS
            # ==========================================================

            freq_raw = vna.query('CALC1:DATA:STIM?')

            freq_hz = np.array(
                [float(x) for x in freq_raw.split(',')]
            )

            # ==========================================================
            # SINGLE SWEEP
            # ==========================================================

            self.log_signal.emit(
                "Executando Single Sweep..."
            )

            vna.write('INIT1:CONT OFF')

            vna.write('INIT1:IMM')

            vna.query('*OPC?')

            # ==========================================================
            # LEITURA
            # ==========================================================

            self.log_signal.emit("Extraindo dados...")

            dados_raw = vna.query(
                'CALC1:DATA? FDAT'
            )

            dados = np.array(
                [float(x) for x in dados_raw.split(',')]
            )

            self.log_signal.emit(
                "Aquisição concluída."
            )

            self.finished_signal.emit(
                dados.tolist(),
                freq_hz
            )

        except Exception as e:

            self.error_signal.emit(str(e))

        finally:

            if vna:

                try:

                    vna.write('INIT1:CONT ON')

                    vna.close()

                except:
                    pass


# ==============================================================================
# THREAD MEDIÇÃO CONTÍNUA
# ==============================================================================

class ContinuousMeasurementWorker(QThread):

    log_signal = pyqtSignal(str)
    update_plot_signal = pyqtSignal(np.ndarray, np.ndarray)
    finished_signal = pyqtSignal(str)
    error_signal = pyqtSignal(str)

    def __init__(
            self,
            filename,
            param,
            num_points,
            freq_start_ghz,
            freq_stop_ghz,
            power_dbm,
            interval_sec
        ):

        super().__init__()

        self.running = True

        self.filename = filename
        self.param = param
        self.num_points = num_points
        self.freq_start_ghz = freq_start_ghz
        self.freq_stop_ghz = freq_stop_ghz
        self.power_dbm = power_dbm
        self.interval_sec = interval_sec

        self.vna_address = 'GPIB0::20::INSTR'

    def stop(self):

        self.running = False

    def run(self):

        rm = pyvisa.ResourceManager()
        vna = None

        try:

            vna = rm.open_resource(self.vna_address)

            vna.write_termination = '\n'
            vna.read_termination = '\n'

            vna.timeout = 30000

            self.log_signal.emit(
                "Conectado ao ZVA40."
            )

            # ==========================================================
            # CONFIGURAÇÃO
            # ==========================================================

            vna.write('*RST')

            time.sleep(2)

            vna.write(
                f"CALC1:PAR:SDEF 'Trc1', '{self.param}'"
            )

            vna.write(
                f'SENS1:FREQ:STAR {self.freq_start_ghz} GHz'
            )

            vna.write(
                f'SENS1:FREQ:STOP {self.freq_stop_ghz} GHz'
            )

            vna.write(
                f'SENS1:SWE:POIN {self.num_points}'
            )

            vna.write(
                f'SOUR1:POW {self.power_dbm}'
            )

            vna.write('FORM ASC')

            vna.write('INIT1:CONT OFF')

            # ==========================================================
            # FREQUÊNCIAS
            # ==========================================================

            freq_raw = vna.query(
                'CALC1:DATA:STIM?'
            )

            freq_hz = np.array(
                [float(x) for x in freq_raw.split(',')]
            )

            header = (
                ['Timestamp'] +
                [f'{f:.3f}' for f in freq_hz]
            )

            # ==========================================================
            # CSV
            # ==========================================================

            if not self.filename.endswith('.csv'):

                self.filename += '.csv'

            with open(
                self.filename,
                mode='w',
                newline=''
            ) as csvfile:

                writer = csv.writer(csvfile)

                writer.writerow(header)

                self.log_signal.emit(
                    f'Arquivo criado: {self.filename}'
                )

                # ======================================================
                # LOOP
                # ======================================================

                while self.running:

                    t0 = time.time()

                    vna.write('INIT1:IMM')

                    vna.query('*OPC?')

                    dados_raw = vna.query(
                        'CALC1:DATA? FDAT'
                    )

                    dados = np.array(
                        [float(x) for x in dados_raw.split(',')]
                    )

                    timestamp = datetime.now().strftime(
                        "%Y-%m-%d %H:%M:%S.%f"
                    )[:-3]

                    row = [timestamp] + dados.tolist()

                    writer.writerow(row)

                    csvfile.flush()

                    self.log_signal.emit(
                        f'[{timestamp}] '
                        f'{len(dados)} pontos capturados.'
                    )

                    self.update_plot_signal.emit(
                        freq_hz / 1e9,
                        dados
                    )

                    elapsed = time.time() - t0

                    wait_time = self.interval_sec - elapsed

                    if wait_time > 0:

                        time.sleep(wait_time)

            self.finished_signal.emit(
                self.filename
            )

        except Exception as e:

            self.error_signal.emit(str(e))

        finally:

            if vna:

                try:

                    vna.write('INIT1:CONT ON')

                    vna.close()

                except:
                    pass


# ==============================================================================
# GUI PRINCIPAL
# ==============================================================================

class ZVA40App(QWidget):

    def __init__(self):

        super().__init__()

        self.curvas_acumuladas = []

        self.cores_curvas = [
            (0, 255, 180),
            (255, 180, 0),
            (0, 170, 255),
            (255, 80, 120),
            (180, 120, 255),
            (0, 255, 80),
            (255, 255, 255)
        ]

        self.indice_cor = 0

        self.initUI()

    # ==========================================================================
    # UI
    # ==========================================================================

    def initUI(self):

        self.setWindowTitle(
            'R&S ZVA40 Controller'
        )

        self.resize(1400, 900)

        self.setStyleSheet("""
            QWidget {
                background-color: #1e1e1e;
                color: #f0f0f0;
                font-size: 15px;
            }

            QLabel {
                font-weight: bold;
            }

            QLineEdit, QComboBox,
            QSpinBox, QDoubleSpinBox {

                background-color: #2d2d2d;
                border: 1px solid #555;
                border-radius: 6px;
                padding: 4px;
            }

            QPushButton {

                border-radius: 8px;
                padding: 6px;
                font-weight: bold;
            }

            QTextEdit {

                background-color: #121212;
                border: 1px solid #444;
                font-family: Consolas;
            }

            QGroupBox {

                border: 1px solid #444;
                border-radius: 10px;
                margin-top: 10px;
                padding: 10px;
                font-weight: bold;
            }
        """)

        layout = QVBoxLayout()

        titulo = QLabel(
            "Rohde & Schwarz ZVA40"
        )

        titulo.setFont(
            QFont("Segoe UI", 24, QFont.Bold)
        )

        layout.addWidget(titulo)

        self.tabs = QTabWidget()

        self.tab_single = QWidget()
        self.tab_continuo = QWidget()

        self.tabs.addTab(
            self.tab_single,
            "Medição Single"
        )

        self.tabs.addTab(
            self.tab_continuo,
            "Medição Contínua"
        )

        layout.addWidget(self.tabs)

        self.setLayout(layout)

        self.criar_tab_single()

        self.criar_tab_continuo()

    # ==========================================================================
    # TAB SINGLE
    # ==========================================================================

    def criar_tab_single(self):

        layout = QVBoxLayout()

        grupo = QGroupBox(
            "Configuração"
        )

        grid = QGridLayout()

        # ==============================================================
        # PARAM
        # ==============================================================

        self.combo_param = QComboBox()

        self.combo_param.addItems(
            ['S11', 'S21']
        )

        self.spin_pontos = QSpinBox()

        self.spin_pontos.setRange(2, 100001)

        self.spin_pontos.setValue(1001)

        self.spin_freq_start = QDoubleSpinBox()

        self.spin_freq_start.setRange(0.01, 40)

        self.spin_freq_start.setValue(1.0)

        self.spin_freq_stop = QDoubleSpinBox()

        self.spin_freq_stop.setRange(0.01, 40)

        self.spin_freq_stop.setValue(4.0)

        self.spin_power = QDoubleSpinBox()

        self.spin_power.setRange(-100, 20)

        self.spin_power.setValue(-10)

        self.input_curve = QLineEdit(
            'Traco_01'
        )

        self.input_csv = QLineEdit(
            'Medicoes_ZVA40.csv'
        )

        self.checkbox_hold = QCheckBox(
            'Hold ON'
        )

        # ==============================================================
        # GRID
        # ==============================================================

        grid.addWidget(QLabel('Parâmetro'), 0, 0)
        grid.addWidget(self.combo_param, 0, 1)

        grid.addWidget(QLabel('Pontos'), 0, 2)
        grid.addWidget(self.spin_pontos, 0, 3)

        grid.addWidget(QLabel('Freq Inicial'), 1, 0)
        grid.addWidget(self.spin_freq_start, 1, 1)

        grid.addWidget(QLabel('Freq Final'), 1, 2)
        grid.addWidget(self.spin_freq_stop, 1, 3)

        grid.addWidget(QLabel('Potência'), 2, 0)
        grid.addWidget(self.spin_power, 2, 1)

        grid.addWidget(QLabel('Curve ID'), 2, 2)
        grid.addWidget(self.input_curve, 2, 3)

        grid.addWidget(QLabel('CSV'), 3, 0)
        grid.addWidget(self.input_csv, 3, 1, 1, 3)

        self.btn_medir = QPushButton(
            '▶ Medir'
        )

        self.btn_medir.clicked.connect(
            self.iniciar_medicao
        )

        grid.addWidget(
            self.checkbox_hold,
            4,
            0
        )

        grid.addWidget(
            self.btn_medir,
            4,
            3
        )

        grupo.setLayout(grid)

        layout.addWidget(grupo)

        # ==============================================================
        # PLOT
        # ==============================================================

        pg.setConfigOptions(
            antialias=True
        )

        self.plot_widget = pg.PlotWidget()

        self.plot_widget.setBackground(
            '#111111'
        )

        self.plot_widget.showGrid(
            x=True,
            y=True,
            alpha=0.25
        )

        self.plot_widget.setLabel(
            'bottom',
            'Frequência (GHz)'
        )

        self.plot_widget.setLabel(
            'left',
            'Magnitude'
        )

        self.legend = self.plot_widget.addLegend()

        layout.addWidget(
            self.plot_widget,
            stretch=4
        )

        # ==============================================================
        # LOG
        # ==============================================================

        self.area_log = QTextEdit()

        self.area_log.setReadOnly(True)

        layout.addWidget(
            self.area_log,
            stretch=2
        )

        self.tab_single.setLayout(layout)

    # ==========================================================================
    # TAB CONTÍNUA
    # ==========================================================================

    def criar_tab_continuo(self):

        layout = QVBoxLayout()

        grupo = QGroupBox(
            'Medição Contínua'
        )

        grid = QGridLayout()

        self.input_cont_file = QLineEdit(
            'monitoramento.csv'
        )

        self.spin_interval = QDoubleSpinBox()

        self.spin_interval.setRange(0.1, 3600)

        self.spin_interval.setValue(1.0)

        self.btn_start_cont = QPushButton(
            '▶ START'
        )

        self.btn_stop_cont = QPushButton(
            '■ STOP'
        )

        self.btn_stop_cont.setEnabled(False)

        self.btn_start_cont.clicked.connect(
            self.iniciar_continua
        )

        self.btn_stop_cont.clicked.connect(
            self.parar_continua
        )

        grid.addWidget(QLabel('Arquivo CSV'), 0, 0)
        grid.addWidget(self.input_cont_file, 0, 1)

        grid.addWidget(QLabel('Intervalo (s)'), 1, 0)
        grid.addWidget(self.spin_interval, 1, 1)

        grid.addWidget(self.btn_start_cont, 2, 0)
        grid.addWidget(self.btn_stop_cont, 2, 1)

        grupo.setLayout(grid)

        layout.addWidget(grupo)

        # ==============================================================
        # PLOT CONTÍNUO
        # ==============================================================

        self.plot_cont = pg.PlotWidget()

        self.plot_cont.setBackground(
            '#111111'
        )

        self.plot_cont.showGrid(
            x=True,
            y=True,
            alpha=0.25
        )

        self.plot_cont.setLabel(
            'bottom',
            'Frequência (GHz)'
        )

        self.plot_cont.setLabel(
            'left',
            'Magnitude'
        )

        layout.addWidget(
            self.plot_cont,
            stretch=4
        )

        # ==============================================================
        # LOG CONTÍNUO
        # ==============================================================

        self.log_cont = QTextEdit()

        self.log_cont.setReadOnly(True)

        layout.addWidget(
            self.log_cont,
            stretch=2
        )

        self.tab_continuo.setLayout(layout)

    # ==========================================================================
    # LOG
    # ==========================================================================

    def log(self, text):

        self.area_log.append(text)

    # ==========================================================================
    # MEDIÇÃO SINGLE
    # ==========================================================================

    def iniciar_medicao(self):

        if not self.checkbox_hold.isChecked():

            self.plot_widget.clear()

            self.legend = self.plot_widget.addLegend()

        param = self.combo_param.currentText()

        pontos = self.spin_pontos.value()

        fstart = self.spin_freq_start.value()

        fstop = self.spin_freq_stop.value()

        power = self.spin_power.value()

        self.worker = ZVA40Worker(
            param,
            pontos,
            fstart,
            fstop,
            power
        )

        self.worker.log_signal.connect(
            self.log
        )

        self.worker.error_signal.connect(
            self.erro_medicao
        )

        self.worker.finished_signal.connect(
            self.medicao_concluida
        )

        self.worker.start()

    # ==========================================================================
    # ERRO
    # ==========================================================================

    def erro_medicao(self, err):

        QMessageBox.critical(
            self,
            'Erro',
            err
        )

        self.log(f'ERRO: {err}')

    # ==========================================================================
    # MEDIÇÃO CONCLUÍDA
    # ==========================================================================

    def medicao_concluida(
        self,
        dados,
        freq_hz
    ):

        dados = np.array(dados)

        freq_ghz = freq_hz / 1e9

        cor = self.cores_curvas[
            self.indice_cor % len(self.cores_curvas)
        ]

        self.indice_cor += 1

        pen = pg.mkPen(
            color=cor,
            width=3
        )

        self.plot_widget.plot(
            freq_ghz,
            dados,
            pen=pen,
            name=self.input_curve.text()
        )

        self.salvar_single_csv(
            freq_hz,
            dados
        )

        self.log("Medição concluída.")

    # ==========================================================================
    # SALVAR SINGLE CSV
    # ==========================================================================

    def salvar_single_csv(
        self,
        freq_hz,
        dados
    ):

        filename = self.input_csv.text()

        if not filename.endswith('.csv'):

            filename += '.csv'

        with open(
            filename,
            mode='w',
            newline=''
        ) as csvfile:

            writer = csv.writer(csvfile)

            writer.writerow([
                'Frequency_Hz',
                'Magnitude'
            ])

            for f, d in zip(freq_hz, dados):

                writer.writerow([f, d])

        self.log(
            f'CSV salvo: {filename}'
        )

    # ==========================================================================
    # CONTÍNUA
    # ==========================================================================

    def iniciar_continua(self):

        self.plot_cont.clear()

        param = self.combo_param.currentText()

        pontos = self.spin_pontos.value()

        fstart = self.spin_freq_start.value()

        fstop = self.spin_freq_stop.value()

        power = self.spin_power.value()

        interval = self.spin_interval.value()

        filename = self.input_cont_file.text()

        self.cont_worker = ContinuousMeasurementWorker(
            filename,
            param,
            pontos,
            fstart,
            fstop,
            power,
            interval
        )

        self.cont_worker.log_signal.connect(
            self.log_cont.append
        )

        self.cont_worker.update_plot_signal.connect(
            self.atualizar_plot_cont
        )

        self.cont_worker.error_signal.connect(
            lambda e: QMessageBox.critical(
                self,
                'Erro',
                e
            )
        )

        self.cont_worker.finished_signal.connect(
            lambda f:
            self.log_cont.append(
                f'Finalizado: {f}'
            )
        )

        self.cont_worker.start()

        self.btn_start_cont.setEnabled(False)

        self.btn_stop_cont.setEnabled(True)

    # ==========================================================================
    # STOP CONTÍNUA
    # ==========================================================================

    def parar_continua(self):

        self.cont_worker.stop()

        self.btn_start_cont.setEnabled(True)

        self.btn_stop_cont.setEnabled(False)

    # ==========================================================================
    # PLOT CONTÍNUO
    # ==========================================================================

    def atualizar_plot_cont(
        self,
        freq_ghz,
        dados
    ):

        self.plot_cont.clear()

        self.plot_cont.plot(
            freq_ghz,
            dados,
            pen=pg.mkPen(
                width=3
            )
        )


# ==============================================================================
# MAIN
# ==============================================================================

if __name__ == '__main__':

    app = QApplication(sys.argv)

    janela = ZVA40App()

    janela.showMaximized()

    sys.exit(app.exec_())