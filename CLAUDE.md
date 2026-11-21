# Supervisório de linha com detecção de gargalo (TCC)

TCC de Engenharia Elétrica (grupo do Kaique). Apresentação em feira em **19/12/2026**; a banca avalia o projeto e a documentação.
Doc de escopo completo (Google Docs): https://docs.google.com/document/d/1fr4VAOrUulMosGTZPRKXAhV1013IwAU4dm9EHT7m02c/edit

## O que o sistema faz

Um supervisório que lê **5 máquinas em sequência** (cada uma depende da anterior, com fila entre elas) via **Modbus RTU sobre RS485**, mostra o estado de cada uma em tempo real, guarda o histórico e aponta qual máquina é o **gargalo** da linha.

## Decisões já tomadas

- Software próprio em **Python** (simulador + coletor) e **JavaScript** (dashboard web). Sem SCADA comercial.
- **100% simulado** primeiro. Hardware físico é opcional e vem depois (opção A: 2 máquinas com ESP32 + MAX485; opção B: 1 CLP FX3U real + 1 ESP32). As máquinas que não forem físicas continuam simuladas.
- O simulador fala **Modbus RTU de verdade**, para trocar por hardware sem mudar código: só o nome da porta. No Windows não há `socat`: o padrão é `socket://127.0.0.1:5020` (quadros RTU sobre TCP local, sem driver); para porta serial virtual de verdade, usar com0com (par COM10/COM11).
- **Somente leitura**: o coletor usa apenas as funções Modbus 01 a 04. Nunca 05, 06, 15 ou 16. É requisito de segurança do TCC (nada liga máquina pela tela).
- Histórico em **SQLite**.
- Dashboard abre em 1 ou N telas (qualquer navegador na rede). Precisa ser bonito: é o que vende o projeto na feira.
- Fora de escopo: MQTT, Node-RED, MES completo, RAG/LangChain, comando remoto, apontamento de motivo de parada.
- **Painel das Máquinas** (simulador, porta 8001): faz o papel dos botões físicos de cada máquina (liga/desliga, emergência, falha, cabo, endereço Modbus, cenário). Não é comando remoto pelo supervisório: roda no simulador, separado do SCADA, que continua só lendo. Com hardware real, ele some e os botões são os da máquina. Sem `--pin` ele só escuta em 127.0.0.1; com `--pin` abre na rede (tablet na feira) e todo comando exige o PIN (5 erros = 30 s de bloqueio por aparelho).

## Arquitetura

```
Simulador (5 escravos, endereços 1–5) --RS485 (porta virtual)--> Coletor (mestre, lê a cada 1 s) --> SQLite --> API + Dashboard web
```

## Mapa de registradores (PROPOSTA, ainda a validar com o grupo)

Igual para todas as máquinas, endereços 1 a 5.

| Tipo | Endereço | Significado |
|---|---|---|
| Entrada discreta (FC02) | 0 | Ligada |
| Entrada discreta | 1 | Emergência acionada |
| Entrada discreta | 2 | Falha |
| Entrada discreta | 3 | Em ciclo (produzindo) |
| Entrada discreta | 4 | Peça na entrada |
| Entrada discreta | 5 | Saída ocupada |
| Registrador de entrada (FC04) | 0–1 | Contador de peças (32 bits) |
| Registrador de entrada | 2 | Contador de refugo |
| Registrador de entrada | 3 | Código de falha |

## Estados (derivados no coletor, nesta ordem de prioridade)

1. Sem comunicação: timeout Modbus
2. Emergência: bit 1
3. Falha: bit 2
4. Desligada: bit 0 = 0
5. Produzindo: bit 3
6. Bloqueada: terminou a peça e a saída está ocupada (bit 5)
7. Aguardando peça: ligada, sem falha, sem peça na entrada (bit 4 = 0)

Limite conhecido: o CLP não sabe *por que* uma máquina saudável parou. No TCC isso aparece como "parada não justificada".

## Detecção do gargalo

Gargalo = máquina com maior % de tempo ativo (produzindo + falha), confirmada pelo padrão: as máquinas antes dela ficam bloqueadas e as depois dela ficam aguardando peça.
**Não** usar o critério antigo `utilização + 10 × fila`: ele falhava no cenário com melhoria (apontava Processamento mesmo com Inspeção a 92%).

## Material existente

- `simulacao_tcc.py` (protótipo antigo): modelo de linha de 4 estações com buffers, falhas e defeitos. Reaproveitar a lógica de linha (tempos de ciclo, buffers, falhas), estendendo para 5 máquinas + emergência + desligada. O Modbus e o MQTT de lá são falsos (em memória) e devem ser substituídos.

## Cronograma

- Semana 1 (até 27/11): mapa de registradores, simulador das 5 máquinas, decidir e comprar hardware.
- Semana 2 (até 04/12): coletor, banco, lógica de estados e cálculo do gargalo.
- Semana 3 (até 11/12): dashboard (tempo real, histórico por período, gargalo, várias telas).
- Semana 4 (até 19/12): integrar hardware, ensaiar a demo, documentação final.

## Pendências abertas

- Escolher o ramo da fábrica fictícia e os nomes das 5 máquinas (por enquanto: nomes genéricos).
- Decidir entre opção A e B do hardware.
- Validar o mapa de registradores e a lista de estados com o grupo.

### A confirmar com o grupo (decisões assumidas na implementação)

Confirmar no final ou quando o assunto voltar. Até lá, o código segue o que está aqui.

1. **Saída ocupada (bit 5)** liga só quando a máquina terminou a peça e não tem onde entregar (não quando a fila de saída está cheia mas ela ainda produz). Bate com a definição de "Bloqueada".
2. **Contador de 32 bits**: palavra alta primeiro (registrador 0). Conferir a ordem que o CLP FX3U usa quando entrar hardware.
3. **Contador de peças inclui o refugo**; a peça refugada sai por calha própria e não segue na linha.
4. **Estado extra "Parada não justificada"**: ligada, sem falha, com peça e sem produzir. O simulador hoje nunca gera essa situação.
5. **Parâmetros provisórios**: tempos de ciclo, MTBF, reparo e refugo em `CENARIOS` (`simulador/modelo.py`); nomes das máquinas em `NOMES` (`mapa.py`).
6. **"Sem comunicação" só após 3 leituras seguidas sem resposta** (1 perdida é ruído normal de RS485); até lá vale o último estado conhecido.
7. **O % de cada estado exclui o tempo sem comunicação** (não se sabe o que a máquina fez). Peças feitas durante a queda entram no histórico na hora em que a comunicação volta.
8. **Gargalo**: janela padrão de 15 min no terminal e exige pelo menos 60 s observados por máquina; "confirmado" só se *todas* as vizinhas seguem o padrão (antes: bloqueada > aguardando; depois: aguardando > bloqueada).
9. **Cores da marca provisórias** no dashboard: azul `#0B2E59` e grená `#7A1F2B` (`web/css/app.css`, `--marca-azul`/`--marca-grena`). Trocar pelos códigos oficiais da empresa.
10. **Cor de cada estado** (decidida em 20/11): verde = produzindo; vermelho = falha, emergência, desligada, parada não justificada; amarelo = bloqueada, aguardando peça; cinza = sem comunicação. Fonte única: `CATEGORIA` em `coletor/estados.py`.

## Próximo passo

Prontos e testados (ver README): simulador, coletor, API (FastAPI, só leitura) e dashboard web (sinótico ao vivo + histórico, tema escuro/claro, fontes locais). Decisões visuais em `web/DESIGN.md`. `python iniciar.py` sobe tudo (atalhos em `tcc.cmd`: `.\tcc demo`, `.\tcc feira PIN`, `.\tcc testes`).

Painel das Máquinas pronto (troca de endereço Modbus ao vivo, com conflito simulado; troca de cenário ao vivo). Possíveis próximos: visão "andon" para TV distante, roteiro da demo, documentação final para a banca.

## Dashboard: como trabalhar nele

- Skills de UI instaladas em `.claude/skills/` (origem em `FONTES.md`): seguir `anti-ui-slop` (playbooks `operate`/`craft`) e `ui-ux-pro-max`.
- Antes de dar por pronto, renderizar e olhar: Chrome headless (`--screenshot`) em 1920×1080 (TV, os dois temas) e celular. O headless não renderiza abaixo de 500 px: para 390 px, pôr a página num `<iframe width=390>`.
- Testar os estados: dado desatualizado (coletor parado), banco inexistente (503), gargalo sem dados.
