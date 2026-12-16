# ZVA40 Controller

Aquisição de parâmetros S (S11, S21) no analisador de redes **Rohde & Schwarz ZVA40**, via GPIB/VISA. Faz medições únicas e medições contínuas de longa duração, com intervalo adaptativo, temperatura e marcação de eventos.

**Baixar o instalador:** [última versão](https://github.com/BrianLahr/ZVA40-Controller-releases/releases/latest) (Windows 10/11, 64 bits). Depois de instalado, o programa se atualiza sozinho.

> A versão 4 é uma reescrita completa. A v3 (arquivo único) está em `old/GUI_ZVA40_v3.py` e no commit `2cff3b0`, caso seja preciso voltar a ela.

## O que mudou em relação à v3

| Problema na v3 | Como ficou na v4 |
|---|---|
| Reenviava frequência/pontos/potência a cada medição e podia invalidar a calibração sem avisar | Por padrão usa a configuração atual do VNA e não altera nada. Mostra o estado da calibração na barra de status e avisa antes de medir fora da faixa calibrada |
| Só um parâmetro por vez | S11 e S21 do **mesmo sweep** |
| Lia o dado formatado da tela (`FDAT`), sem fase | Lê os dados complexos corrigidos (`SDAT`) e grava magnitude **e** fase |
| "Medir" funcionava durante a medição contínua (dois acessos ao GPIB ao mesmo tempo) | Todo acesso ao VNA passa por uma única thread, e a interface bloqueia o que não pode ser usado |
| Um timeout encerrava a medição contínua | Tenta de novo, faz *device clear*, reconecta sozinho e registra tudo em `events.csv` |
| STOP demorava até um intervalo inteiro | Para em menos de 1 s |
| Fechar a janela no meio da medição podia travar | Pede confirmação, termina de gravar e fecha |
| CSV sem metadados | Uma pasta por sessão, com `metadata.json` (instrumento, ajustes, calibração, versões) |
| Configurações perdidas a cada abertura | Tudo é lembrado entre sessões |
| — | Intervalo adaptativo, temperatura (digitada ou lida sozinha do Arduino do controle de temperatura), eventos, gráficos de evolução e mapa |
| — | Visualizador de sessões gravadas, com animação das curvas (inclusive só dos trechos em modo rápido) e exportação em GIF |
| — | Simulador de ZVA40 para treinar e testar sem o VNA, e 49 testes automáticos |
| — | Instalador que atualiza a versão anterior no lugar, e atualização automática |

## Rodar a partir do código

Na primeira vez, crie o ambiente (precisa de internet):

```powershell
cd C:\Users\Telecom\Documents\Brian\ZVA40-Controller
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
```

Depois, para abrir o programa:

```powershell
.venv\Scripts\python run_zva40.py
```

É preciso ter o NI-VISA instalado para falar com o VNA. Sem ele, só o simulador (`SIM::ZVA40`) funciona.

## Uso rápido

1. **Calibre no próprio ZVA**, no canal 1, com a faixa e o número de pontos que você vai usar.
2. No programa, escolha o endereço (normalmente `GPIB0::20::INSTR`) e clique em **Conectar**.
3. Deixe marcado **Usar a configuração atual do VNA**. A barra de status deve mostrar **Calibração OK** (ou **Calibração ligada**, se o firmware não informar a faixa calibrada).
4. Marque **S11** e **S21**.
5. **Medição única**: dê um rótulo e clique em **Medir**. Com "Manter curvas anteriores" marcado, as curvas se acumulam. **Salvar curvas…** grava todas as curvas do gráfico num CSV, mais um `.json` com os metadados.
6. **Medição contínua**: escolha a pasta e o nome da sessão, ajuste os intervalos e clique em **Iniciar medição contínua**.
   - **Marcar evento** (ou Enter no campo de texto) grava uma anotação com horário, por exemplo "gelo começou a crescer".
   - Com a temperatura em **Digitada**, você pode atualizar o valor durante a medição: cada sweep grava o valor atual.

### Temperatura lida do Arduino

O Arduino do controle de temperatura (`programa_final.ino`: DS18B20 + PID da Peltier) envia pela USB, cerca de 1 vez por segundo, linhas `Meta: -20.00 C | Atual: 3.94 C | PWM Aplicado: 128.00`. O programa lê essas linhas sozinho. Não é preciso mudar o firmware nem deixar o Arduino IDE aberto.

1. **Feche o Monitor Serial do Arduino IDE**: só um programa pode usar a porta COM por vez.
2. Em **Temperatura**, escolha **Arduino / porta serial** e **Baud** 9600. A lista **Porta** mostra cada porta com o nome do dispositivo (por exemplo `COM3 · USB-SERIAL CH340`) e já vem com o Arduino escolhido. Se você ligou o Arduino depois de abrir o programa, clique em ⟳ ao lado da lista. Clique em **Conectar porta**.
3. Abaixo do botão aparece a leitura ao vivo (temperatura, meta, PWM e há quantos segundos chegou), e a barra de status ganha um selo com a temperatura. Na aba **Evolução**, o gráfico de temperatura mostra a leitura contínua (linha), a meta (tracejada) e a temperatura atribuída a cada sweep (pontos).
4. Inicie a medição contínua normalmente. Cada sweep grava a leitura mais recente, e **todas** as leituras vão para `temperature.csv`.

Detalhes:
- O programa abre a porta sem reiniciar o Arduino, para o PID não recomeçar do zero.
- Leitura com mais de 10 s, ou erro do sensor (`Erro na leitura do sensor`, -127 °C ou 85 °C do DS18B20), deixa a temperatura do sweep **em branco** em vez de gravar um valor errado. O erro do sensor também vira um evento em `events.csv`.
- Se o cabo USB cair, o programa tenta reabrir a porta sozinho, e a medição do VNA continua.
- Se a porta estava conectada ao fechar o programa, ela é reconectada ao abrir de novo.
- A porta **SIM** é um Arduino simulado, para treinar sem o hardware.

O programa cria traços próprios no VNA (`ZCTL_S11`, `ZCTL_S21`) e não mexe nos seus. Ao desconectar, o VNA volta ao sweep contínuo e ao painel frontal.

### Intervalo adaptativo

A cada sweep, o programa encontra a ressonância de cada parâmetro (por padrão: mínimo de |S21| e máximo de |S11|, com interpolação parabólica entre pontos). Se, de um sweep para o outro, a ressonância do parâmetro escolhido em **Gatilho usa** andar mais que **Gatilho Δf**, ou o nível mudar mais que **Gatilho Δnível**, o programa passa a medir no **Intervalo rápido**. Volta ao **Intervalo normal** depois de N sweeps calmos seguidos.

Como escolher os limites:
- Rode alguns minutos com o sistema estável e veja, na aba **Evolução**, quanto a ressonância varia só de ruído.
- Use um gatilho de 3 a 5 vezes essa variação.
- Os gatilhos comparam sweeps seguidos. Se o intervalo normal for longo, uma deriva lenta também acumula variação, então ajuste para não disparar à toa.

### Visualizador de sessões

Para rever uma sessão já gravada, ou a que está sendo gravada:
- botão **Sessões gravadas**, no topo da janela;
- botão **Rever**, ao lado de "Abrir pasta da sessão" (funciona também durante a medição: use **Recarregar** para trazer os sweeps novos);
- atalho **ZVA40 - Visualizador de sessões** no menu Iniciar, que abre só o visualizador. Serve também para analisar com o programa de medição aberto, ou num computador sem o VNA.

A lista no topo mostra as sessões da pasta de dados. Também dá para usar **Abrir pasta…** ou arrastar a pasta de uma sessão para a janela.

| Parte da tela | O que mostra |
|---|---|
| Resumo | nome, início, duração, sweeps normais e rápidos, intervalos e gatilhos, intervalo real entre sweeps, faixa, pontos, IFBW, calibração, instrumento, temperatura (faixa, leituras do Arduino e erros do sensor), deslocamento da ressonância, tamanho e pasta |
| Trechos rápidos | cada trecho em modo rápido, com horário, número de sweeps e quanto a ressonância andou. Um clique vai para o trecho; um duplo clique toca o trecho |
| Eventos | eventos da sessão; um clique vai para o instante do evento |
| Curvas | S11 e S21 (dB ou fase) do sweep escolhido, com o ponto da ressonância e o **rastro** das N curvas anteriores, esmaecidas |
| Linha do tempo | ressonância, nível e temperatura no tempo, com os trechos rápidos em laranja e os eventos tracejados. Clique ou arraste a linha branca para escolher o sweep |
| Mapa de calor | frequência × sweep, com a cor indicando o dB. Os trechos rápidos aparecem em faixas laranja. Clique para ir ao sweep |
| Log da sessão | o `session.log` |

**Animação**: ▶ toca os sweeps em **Sessão inteira**, **Só trechos rápidos** (pula de um trecho para o outro, com uma pausa curta) ou **Trecho selecionado**, de 1 a 30 sweeps por segundo. Atalhos: barra de espaço (tocar/pausar), ← → (sweep anterior/próximo), Home e End.
- **Zoom na ressonância** enquadra só a região por onde a ressonância andou nos sweeps que vão ser tocados. Com 4001 pontos de 1 a 5 GHz, a ressonância ocupa uma fração pequena da tela, então é o melhor jeito de ver o deslocamento. **Faixa inteira** volta à faixa toda.
- **Escala fixa** mantém os eixos iguais em todos os sweeps, para a animação não "pular".

**Exportar**:
- **Exportar GIF…**: animação dos sweeps escolhidos, só com as curvas ou com as curvas e a linha do tempo. Usa o zoom, o rastro e os parâmetros da tela. Acima de 400 sweeps, usa 1 a cada N.
- **Salvar imagem…**: PNG do que está na tela.
- **Sweep em CSV…**: frequência e, para cada parâmetro, dB e fase do sweep escolhido.

Uma sessão de 1 hora com 4001 pontos (cerca de 40 a 110 MB) abre em poucos segundos.

A mesma leitura pode ser feita num script ou notebook:

```python
from zva40ctl.storage.reader import load_session
s = load_session(r"C:\...\20261216_140000_sensor_gelo")
f_hz, s21_db = s.curve(10, "S21")              # 11º sweep
s.features["S21"].freq_hz                      # ressonância de cada sweep
s.fast_segments()                              # trechos em modo rápido: (primeiro, último)
```

Para gerar uma sessão de exemplo sem o VNA (é ela que aparece nos testes):

```powershell
.venv\Scripts\python -m zva40ctl.storage.demo "$env:USERPROFILE\Documents\ZVA40_dados" --minutes 60 --points 4001
```

## Arquivos gravados

**Medição contínua**: uma pasta `AAAAMMDD_HHMMSS_<sessão>` com:

| Arquivo | Conteúdo |
|---|---|
| `metadata.json` | instrumento (`*IDN?`), ajustes usados, calibração no início, configurações do programa, versões |
| `S21_dB.csv`, `S21_phase_deg.csv` (o mesmo para S11) | uma linha por sweep: `timestamp`, `elapsed_s`, `temperature_C` e um valor por frequência (cabeçalho em Hz) |
| `features.csv` | por sweep: modo (normal/rápido), temperatura, calibração ligada, frequência e nível da ressonância de cada parâmetro |
| `events.csv` | eventos marcados, entrada no modo rápido, falhas e reconexões, erros do sensor de temperatura |
| `temperature.csv` | só com a fonte **Arduino / porta serial**: todas as leituras (~1 por segundo) com `timestamp`, `elapsed_s`, `temperature_C`, `setpoint_C`, `pwm`, `status` e a linha original |
| `session.log` | log completo da sessão |

Cada linha é gravada e forçada para o disco assim que o sweep termina. Se o eixo de frequência mudar no meio da sessão, a gravação continua em arquivos `_part2`.

Exemplo de leitura em Python:

```python
import pandas as pd
s21 = pd.read_csv("S21_dB.csv", parse_dates=["timestamp"])
freq_hz = s21.columns[3:].astype(float)
feat = pd.read_csv("features.csv", parse_dates=["timestamp"])
```

## Validação no VNA real

**Situação:** em 16/12/2026 a v4 mediu no ZVA40 real ligado por **cabo de rede** (`TCPIP0::<ip>::inst0::INSTR`) e já foi usada em medições do experimento. A ligação por **GPIB** com o adaptador NI GPIB-USB-B ainda não foi testada com a v4: o NI-488.2 18.x não reconhece esse adaptador (é preciso o 17.6).

Use o roteiro abaixo ao ligar o programa a outro VNA ou computador, depois de mudanças no driver, ou para conferir um item específico. Se algo falhar, anote o que aconteceu; a v3 continua em `old/GUI_ZVA40_v3.py`.

1. **Conexão:** conecte em `TCPIP0::<ip>::inst0::INSTR` (rede) ou `GPIB0::20::INSTR` (GPIB). O `*IDN?` do ZVA deve aparecer abaixo do botão, o selo deve dizer **Conectado** e a aba Log não deve ter avisos em vermelho.
2. **Calibração:** com o VNA calibrado, o selo deve ficar verde. Clique em **Faixa da calibração** e confira se os campos recebem a faixa que você calibrou. Se aparecer um aviso de que o firmware não informa a faixa, tudo bem: o selo fica em **Calibração ligada**.
3. **Mesmos dados da tela:** faça uma medição única de S11 e S21. Na tela do ZVA devem aparecer os traços `ZCTL_S11` e `ZCTL_S21`. Ponha um marcador do VNA na ressonância e compare com o marcador do gráfico: a frequência e o nível devem bater, dentro do ruído.
4. **Padrões conhecidos:** com um cabo *thru* entre as portas, |S21| ≈ 0 dB. Com *open* ou *short* na porta 1, |S11| ≈ 0 dB. Isso confirma que os dados saem corrigidos.
5. **Comparação com a v3:** meça o mesmo sensor na v3 e na v4 e compare as curvas de S21 em dB. A diferença deve ficar no nível do ruído.
6. **Contínua curta (10 min):** intervalo normal de 30 s, rápido de 5 s, adaptativo ligado. Mexa no sensor (encoste o dedo, por exemplo) e veja o selo mudar para **Contínua · RÁPIDO** e a faixa amarela aparecer na aba Evolução. Marque um evento, clique em **Parar** (deve parar em até 1 s) e abra a pasta da sessão para conferir os arquivos.
7. **Queda de comunicação (opcional):** numa sessão de teste, desconecte o cabo GPIB por cerca de 30 s. O selo deve mostrar "reconectando" e, ao reconectar o cabo, a medição deve continuar sozinha. Confira `events.csv`.
8. **Transferência binária (opcional):** repita o item 3 com **Transferência binária** ligada. Se houver erro, deixe desligada: a diferença de velocidade é pequena.

Comandos SCPI que podem não existir em todo firmware (o programa trata a falta sozinho; se a aba Log mostrar aviso sobre eles, anote):
- `SENS1:CORR:DATA:PAR?`, usado para saber a faixa calibrada. Se o firmware não tiver esse comando, o programa trata a falta sozinho.
- `DISP:WIND1:TRAC:EFE`, usado para mostrar os traços na tela. Se falhar, só gera um aviso, e os dados continuam sendo medidos.

## Desenvolvimento

```
zva40ctl/
  driver/        zva40.py (SCPI), simulator.py (ZVA40 simulado)
  acquisition/   worker.py (thread do VNA, novas tentativas, reconexão),
                 scheduler.py (intervalo adaptativo), features.py (ressonância),
                 temperature.py (digitada / serial), serial_monitor.py (leitura contínua do Arduino + simulador)
  storage/       writer.py (sessões e CSVs), reader.py (leitura de sessões),
                 demo.py (sessão de exemplo sintética)
  gui/           main_window.py, plots.py, session_viewer.py, theme.py, i18n.py
  updater.py     atualização automática (canal, download conferido, instalador)
tests/           test_core.py, test_updater.py, test_serial_monitor.py, test_reader.py (pytest),
                 gui_smoke.py (roteiro da interface)
tools/           release.ps1 (testes, executável, instaladores, latest.json, publicação)
old/             versões anteriores (v1–v3 e scripts de teste)
```

Para rodar os testes:

```powershell
.venv\Scripts\python -m pytest -q
```

Para rodar o roteiro da interface, que gera capturas de tela:

```powershell
.venv\Scripts\python tests\gui_smoke.py smoke_out
```

## Instalação e atualização

### Instaladores

| Arquivo | Para quê |
|---|---|
| `ZVA40_Controller_Setup_<versão>.exe` (~40 MB) | Instala ou atualiza o programa. Também é o arquivo que a atualização automática baixa. |
| `ZVA40_Controller_Setup_<versão>_com_NI-VISA.exe` (~1 GB) | Computador novo, sem NI-VISA. Só instala o NI-VISA se ele estiver faltando. |

O instalador usa o mesmo identificador da versão 2.0, então **atualiza a instalação existente no lugar**: mesma pasta (`C:\Program Files\ZVA40 Controller`), mesmos atalhos e mesma entrada em "Aplicativos instalados". Não precisa desinstalar a versão antiga. Os dados das medições e as configurações do usuário não são tocados.

Se o programa estiver aberto, o instalador pede para fechá-lo. O programa também não abre duas cópias ao mesmo tempo, porque duas cópias brigariam pelo GPIB.

### Atualização automática

Ao abrir, o programa consulta o **canal de atualização** no máximo a cada 6 horas. Se houver versão nova, aparece uma faixa no topo da janela com **Atualizar agora**, **Novidades**, **Pular esta versão** e **Depois**.

Ao clicar em **Atualizar agora**, o programa:
1. baixa o instalador e confere o SHA-256 e o tamanho;
2. fecha, desconectando o VNA com segurança;
3. roda o instalador em modo silencioso (o Windows pede permissão de administrador);
4. abre o programa de novo, já atualizado.

A atualização fica bloqueada durante uma medição contínua. O botão **Atualizações**, no topo da janela, permite verificar na hora, desligar a verificação automática e trocar o canal.

**Canal de atualização:** é a URL ou a pasta onde fica o `latest.json`.
- **Pasta de rede do laboratório**, por exemplo `\\servidor\lab\ZVA40Controller`. Simples e não depende de internet.
- **Release de um repositório público no GitHub** (o padrão): [`BrianLahr/ZVA40-Controller-releases`](https://github.com/BrianLahr/ZVA40-Controller-releases), um repositório só de instaladores. O canal é `https://github.com/BrianLahr/ZVA40-Controller-releases/releases/latest/download/latest.json`.

O padrão fica em `DEFAULT_FEED`, em `zva40ctl/updater.py`, e pode ser trocado na interface ou pela variável de ambiente `ZVA40_UPDATE_FEED`.

### Publicar uma versão nova

1. Mude `__version__` em `zva40ctl/__init__.py`, por exemplo para `4.0.1`.
2. Escreva a seção `## 4.0.1` no `CHANGELOG.md`. Ela vira o texto de **Novidades** no programa.
3. Faça o commit.
4. Gere a versão:

```powershell
.\tools\release.ps1
```

O script roda os testes, gera o programa (`dist\ZVA40_Controller\`), o instalador e o `Installer\latest.json`. Sem as opções abaixo, nada é publicado.

- `-WithVISA`: também gera o instalador com NI-VISA. Precisa da pasta `NI4882_1760f0` na raiz e demora alguns minutos.
- `-PublishFolder "\\servidor\lab\ZVA40Controller"`: copia o instalador e o `latest.json` para o canal em pasta.
- `-GitHubRepo "BrianLahr/ZVA40-Controller-releases"`: cria o release no GitHub com o instalador e o `latest.json`.
- `-TestBuild`: variante de teste, que instala só para o usuário, em outra pasta, sem tocar na instalação real.

O script precisa do Inno Setup 6, que pode ser instalado com `winget install JRSoftware.InnoSetup --scope user`.

O instalador não é assinado digitalmente. Ao abrir um instalador baixado pelo navegador, o Windows pode mostrar "O Windows protegeu o computador": clique em **Mais informações** e depois em **Executar assim mesmo**. A atualização automática não passa por esse aviso.

O log do programa fica em `%LOCALAPPDATA%\ZVA40Controller\logs`, e o log da última atualização em `update_install.log`, na mesma pasta.

## Licença

Código aberto sob a [licença MIT](LICENSE). As bibliotecas usadas têm licenças próprias; o PySide6 (Qt for Python) é LGPL e é distribuído como bibliotecas separadas dentro da pasta do programa.
