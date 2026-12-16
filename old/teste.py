import pyvisa
import sys

def testar_vna():
    try:
        # 1. Inicializa o Resource Manager usando a biblioteca NI-VISA
        # O PyVISA detecta automaticamente a instalação da NI que você escolheu
        rm = pyvisa.ResourceManager()
        
        print("--- Recursos encontrados no sistema ---")
        recursos = rm.list_resources()
        for res in recursos:
            print(f"Encontrado: {res}")
        
        if not recursos:
            print("Nenhum instrumento GPIB detectado. Verifique os cabos e o driver NI-488.2.")
            return

        # 2. Conecta ao VNA (Ajuste o '20' se o endereço no painel do VNA for outro)
        vna_address = 'GPIB0::20::INSTR'
        print(f"\nTentando conectar em: {vna_address}...")
        
        vna = rm.open_resource(vna_address)
        
        # Define um timeout de 5 segundos para não travar o Python se o VNA não responder
        vna.timeout = 5000 

        # 3. Comando de Identificação (O clássico *IDN?)
        # O VNA deve retornar algo como: "Rohde-Schwarz,ZVA40,..."
        identificacao = vna.query('*IDN?')
        print(f"Sucesso! Resposta do VNA: {identificacao}")

        # 4. Limpa erros anteriores no VNA
        vna.write('*CLS')
        
        # 5. Fecha a conexão
        vna.close()
        print("\nConexão encerrada corretamente.")

    except pyvisa.errors.VisaIOError as e:
        print(f"\nErro de comunicação VISA: {e}")
    except Exception as e:
        print(f"\nOcorreu um erro inesperado: {e}")

if __name__ == "__main__":
    testar_vna()