# Novidades

O texto de cada versão aparece no botão "Novidades" do aviso de atualização.

## 4.0.0

Reescrita completa do programa.

- S11 e S21 medidos no mesmo sweep, com magnitude e fase (dados complexos corrigidos).
- Por padrão o programa usa a configuração atual do VNA e não mexe na calibração; mostra o estado da calibração e avisa antes de medir fora da faixa calibrada.
- Medição contínua com intervalo adaptativo, temperatura e marcação de eventos.
- Temperatura lida sozinha do Arduino do controle de temperatura (meta, PWM e erros do sensor), gravada em temperature.csv; dispensa digitar a temperatura.
- Visualizador de sessões: resumo da sessão, linha do tempo, mapa de calor e animação das curvas S11/S21, com opção de tocar só os trechos em modo rápido e exportar GIF. Abre pelo botão "Sessões gravadas", pelo botão "Rever" (também durante a medição) ou pelo atalho próprio no menu Iniciar.
- Tenta de novo e reconecta sozinho quando o GPIB falha, sem perder a sessão.
- Uma pasta por sessão, com metadados, ressonância por sweep, eventos e log.
- Nova interface: abas Espectro, Evolução e Mapa; barra de status; português e inglês.
- Atualização automática e instalador que atualiza a versão anterior no lugar.
- Simulador de ZVA40 para treinar sem o equipamento.
