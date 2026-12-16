import pyvisa
import time
import csv
from datetime import datetime

def monitorar_s21():
    rm = pyvisa.ResourceManager()
    vna_address = 'GPIB0::20::INSTR' # Verifique se o endereço é este mesmo
    
    try:
        vna = rm.open_resource(vna_address)
        vna.write_termination = '\n'
        vna.read_termination = '\n'
        vna.timeout = 10000 
        
        print("Conectando e configurando o ZVA40...")
        vna.write('*RST')
        time.sleep(1)
        
        # --- CONFIGURAÇÃO DO SETUP ---
        vna.write("CALC1:PAR:SDEF 'Trc1', 'S21'")
        vna.write('SENS1:FREQ:STAR 1 GHz')
        vna.write('SENS1:FREQ:STOP 4 GHz')
        vna.write('SENS1:SWE:POIN 1001')
        vna.write('SOUR1:POW -10') # Potência de -10 dBm (opcional, ajuste se precisar)
        
        # Modo de transferência ASCII
        vna.write('FORM ASC')
        
        # --- EXTRAIR EIXO X (FREQUÊNCIAS) PARA O CABEÇALHO DO CSV ---
        print("Obtendo eixo de frequências...")
        freqs_raw = vna.query('CALC1:DATA:STIM?')
        freqs_hz = [float(f) for f in freqs_raw.split(',')]
        
        # Formata o cabeçalho (Ex: "1.000 GHz", "1.003 GHz"...)
        cabecalho = ['Timestamp'] + [f"{f/1e9:.3f} GHz" for f in freqs_hz]
        
        # Desliga a varredura contínua para termos controle exato do tempo
        vna.write('INIT1:CONT OFF')
        
        # Nome do arquivo CSV (usa data e hora atual para não sobrescrever arquivos antigos)
        nome_arquivo = f"ZVA40_S21_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        
        print(f"\nCriando arquivo: {nome_arquivo}")
        print("-" * 50)
        print("Iniciando coleta a cada 1 segundo.")
        print(">>> Pressione CTRL+C para parar a medição. <<<")
        print("-" * 50)
        
        # Abre o arquivo CSV em modo de adição (append/write)
        with open(nome_arquivo, mode='w', newline='') as arquivo_csv:
            escritor = csv.writer(arquivo_csv)
            escritor.writerow(cabecalho) # Escreve a primeira linha
            
            try:
                # Loop infinito até você apertar CTRL+C
                while True:
                    tempo_inicio_loop = time.time()
                    
                    # 1. Dispara a varredura e espera terminar
                    vna.write('INIT1:IMM')
                    vna.query('*OPC?') 
                    
                    # 2. Puxa os dados formatados (Magnitude do S21)
                    dados_raw = vna.query("CALC1:DATA? FDAT")
                    valores_s21 = dados_raw.split(',')
                    
                    # 3. Pega o timestamp exato da medição
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                    
                    # 4. Salva a linha no CSV e força a gravação no disco (flush)
                    linha = [timestamp] + valores_s21
                    escritor.writerow(linha)
                    arquivo_csv.flush() 
                    
                    print(f"[{timestamp}] Coletados 1001 pontos de S21.")
                    
                    # 5. Controle rigoroso de 1 segundo
                    # Calcula quanto tempo a medição e o download levaram
                    tempo_decorrido = time.time() - tempo_inicio_loop
                    tempo_espera = 1.0 - tempo_decorrido
                    
                    # Se o processo levou menos de 1 segundo, dorme o tempo restante
                    if tempo_espera > 0:
                        time.sleep(tempo_espera)
                        
            except KeyboardInterrupt:
                print("\n[!] Medição interrompida pelo usuário (CTRL+C).")
                
    except pyvisa.errors.VisaIOError as e:
        print(f"\nErro de Comunicação: {e}")
    except Exception as e:
        print(f"\nErro Inesperado: {e}")
    finally:
        # Tenta voltar o VNA ao normal antes de fechar o Python
        try:
            vna.write('INIT1:CONT ON')
            vna.close()
        except:
            pass
        print(f"Conexão encerrada. Dados salvos em '{nome_arquivo}'.")

if __name__ == "__main__":
    monitorar_s21()