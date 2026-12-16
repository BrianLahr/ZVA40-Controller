import pyvisa
import time

def controlar_zva40():
    # Inicializa o ResourceManager (o padrão agora funciona graças ao driver arrumado)
    rm = pyvisa.ResourceManager()
    
    # Endereço padrão da R&S costuma ser 20 (Ajuste se necessário)
    vna_address = 'GPIB0::20::INSTR'
    
    try:
        vna = rm.open_resource(vna_address)
        
        # O ZVA40 usa o padrão moderno SCPI com terminações '\n'
        vna.write_termination = '\n'
        vna.read_termination = '\n'
        
        # Timeout de 10s (aumente se fizer varreduras com IF Bandwidth muito baixo)
        vna.timeout = 10000 
        
        print("Conectando ao VNA...")
        # Identificação padrão SCPI
        idn = vna.query('*IDN?')
        print(f"Sucesso! Conectado a: {idn.strip()}")
        
        print("\nResetando e configurando o VNA...")
        vna.write('*RST')  # Reseta o equipamento para as configurações de fábrica
        vna.write('*CLS')  # Limpa o registro de erros
        time.sleep(1)      # Dá um fôlego para o sistema operacional do ZVA40
        
        # --- CONFIGURAÇÃO DE PARÂMETROS ---
        # Cria um traço chamado 'Trc1' medindo o parâmetro S21
        vna.write("CALC1:PAR:SDEF 'Trc1', 'S21'")
        
        # Configura as frequências e pontos do Canal 1
        vna.write('SENS1:FREQ:STAR 1 GHz')
        vna.write('SENS1:FREQ:STOP 10 GHz')
        vna.write('SENS1:SWE:POIN 401')   # 401 pontos de medição
        vna.write('SOUR1:POW -10')        # Potência de -10 dBm
        vna.write('SENS1:BAND 10 kHz')    # IF Bandwidth de 10 kHz
        
        # --- EXECUÇÃO DA MEDIÇÃO ---
        print("Iniciando varredura (Single Sweep)...")
        # Desliga a varredura contínua (para garantir que leremos os dados certos)
        vna.write('INIT1:CONT OFF') 
        
        # Dispara uma varredura e usa o *OPC? para o Python esperar ela terminar!
        # Diferente do HP, o ZVA40 entende e responde '1' quando acaba.
        vna.write('INIT1:IMM')
        vna.query('*OPC?') 
        
        # --- EXTRAÇÃO DE DADOS ---
        print("Medição concluída. Transferindo dados...")
        vna.write('FORM ASC') # Formato de transferência ASCII
        
        # O comando FDAT puxa os dados formatados (ex: Magnitude em dB se a tela estiver assim)
        # O comando SDATA puxaria os dados complexos (Parte Real e Imaginária)
        raw_data = vna.query("CALC1:DATA? FDAT")
        
        # Converte a string separada por vírgulas em uma lista de números flutuantes
        valores_y = [float(x) for x in raw_data.split(',')]
        
        print(f"\nExtração perfeita! Recebidos {len(valores_y)} pontos.")
        print("Primeiros 5 valores:", valores_y[:5])
        
    except pyvisa.errors.VisaIOError as e:
        print(f"\nErro de Comunicação VISA: {e}")
        print("Dica: Verificou se o endereço GPIB no ZVA40 é mesmo o 20?")
    except Exception as e:
        print(f"\nErro Inesperado: {e}")
    finally:
        # É uma boa prática reativar a varredura contínua antes de desconectar
        try:
            vna.write('INIT1:CONT ON')
            vna.close()
        except:
            pass
        print("Conexão com o VNA encerrada.")

if __name__ == "__main__":
    controlar_zva40()