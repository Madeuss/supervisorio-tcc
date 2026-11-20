# Dashboard: contrato de design

Referência para quem for mexer na tela. As cores ficam todas em `css/app.css` (`:root`).

## Propósito

Tela de **operação**: em 2 segundos, de longe, dizer quais máquinas estão paradas e onde está
o gargalo. Na feira, também precisa **explicar o método** do gargalo para a banca.

## Cores (convenção da empresa)

| Papel | Uso | Nunca usar para |
|---|---|---|
| Azul da marca `#0B2E59` | cabeçalho, aba ativa, foco, **marcador de gargalo** | status de máquina |
| Grená da marca `#7A1F2B` | faixa do cabeçalho e marca | qualquer coisa perto de status (confunde com parada) |
| Verde | **funcionando**: produzindo | |
| Vermelho | **parada**: falha, emergência, desligada, parada não justificada | |
| Amarelo | **alerta**: bloqueada, aguardando peça (máquina boa, fluxo ruim); dado desatualizado | |
| Cinza | **desconhecido**: sem comunicação | |

A categoria de cada estado vem da API (`/api/config`, definida em `coletor/estados.py`).
Cor nunca é o único sinal: todo estado tem rótulo e ícone, e na linha do tempo os estados de
mesma cor se distinguem por textura (listras, tom mais claro). Os valores dos verdes,
vermelhos e amarelos mudam entre os temas para manter o contraste ≥ 4,5:1 no texto.

**As cores da marca são provisórias**: trocar `--marca-azul` e `--marca-grena` quando o grupo
tiver os códigos oficiais.

## Tipografia

Fira Sans (texto e rótulos) + Fira Code (números, contadores, horários), servidas localmente
em `fontes/` (licença OFL). Números sempre com algarismos tabulares, para não "pular" quando mudam.

## Composição

- **Linha ao vivo** (`/`): sinótico M1→M5 no topo (bloco inteiro na cor do estado, legível
  de longe), indicadores da janela, linha do tempo dos estados e painel do gargalo com as
  evidências do padrão. Janela de 5 min, 15 min ou 1 h (`?janela=`).
- **Histórico** (`/historico`): mesmo vocabulário, para um período escolhido, mais a tabela
  de ocorrências.
- Abaixo de 760 px o sinótico vira coluna; abaixo de 1100 px o painel do gargalo desce.

## Estados de tela obrigatórios

Carregando; servidor fora do ar; banco ainda vazio (coletor nunca rodou); **dado
desatualizado** (coletor parado: última leitura há mais de 5 s, faixa amarela com a hora);
gargalo sem dados suficientes (menos de 60 s observados); gargalo não confirmado pelo padrão;
período do histórico sem dados.

## Painel das Máquinas (simulador, porta 8001)

Outra tela, outro papel: é o painel físico das máquinas, não o supervisório. Por isso a
identidade muda de propósito, para ninguém confundir "tela que lê" com "tela que comanda":
**cabeçalho grená** (o supervisório usa azul), fundo cinza-aço, um "gabinete" por máquina com
lâmpadas (os 6 sinais DI0–DI5), chaves de duas posições e botão de emergência tipo cogumelo
(vermelho sobre placa amarela, trava até rearmar). Mesmas cores de status e mesmas fontes.
Arquivos em `simulador/painel_web/`.

## Movimento

Só transição de cor (200 ms) quando o estado muda. Nada pisca. `prefers-reduced-motion` desliga.
