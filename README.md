# Supervisório de linha com detecção de gargalo

TCC de Engenharia Elétrica. Supervisório que lê 5 máquinas em sequência via Modbus RTU,
mostra o estado de cada uma, guarda o histórico e aponta o gargalo da linha.

## Preparar o ambiente

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Rodar a demo inteira (um comando)

```powershell
python iniciar.py                                  # cenário base, tempo real
python iniciar.py --cenario melhoria --velocidade 5
```

Sobe simulador, coletor e dashboard. Abra **http://localhost:8000**; outras telas da rede abrem
`http://<ip-deste-computador>:8000` (o endereço aparece no log da API, em `dados/logs/api.log`).
O terminal fica com o console do simulador (comandos abaixo); `q` encerra tudo.

## Dashboard

| Endereço | Tela |
|---|---|
| `/` | **Linha ao vivo**: sinótico M1→M5, indicadores, linha do tempo e gargalo com evidências |
| `/historico` | **Histórico** de um período: tempo em cada estado, gargalo, paradas e ocorrências |
| `/api/docs` | documentação da API (só leitura) |

Parâmetros úteis no endereço, para fixar cada TV: `?tema=claro` ou `?tema=escuro`, e
`?janela=300` / `900` / `3600` (5 min, 15 min, 1 h) na tela ao vivo. Sem `?tema`, vale o botão
do cabeçalho (lembrado por navegador).

Cores: verde = funcionando, vermelho = parada (falha, emergência, desligada, parada não
justificada), amarelo = alerta de fluxo (bloqueada, aguardando peça) e dado desatualizado,
cinza = sem comunicação, azul da marca = gargalo. Detalhes e regras em `web/DESIGN.md`.

O dashboard funciona sem internet (fontes incluídas em `web/fontes/`).

## Rodar cada parte separada

Em terminais diferentes, a partir da raiz do projeto:

```powershell
python -m simulador                # 5 escravos RTU, endereços 1–5
python -m coletor                  # mestre: lê tudo a cada 1 s e grava em dados/supervisorio.db
python -m api                      # dashboard em http://localhost:8000
```

O coletor imprime cada mudança de estado na hora e, a cada minuto, o % de tempo em cada estado
nos últimos 15 min, com o gargalo e as evidências do padrão (`--resumo`, `--janela`). Se a porta
cair (simulador reiniciado, adaptador USB solto), ele marca as máquinas como "sem comunicação" e
reabre sozinho. Uma resposta perdida é tolerada: só 3 seguidas viram "sem comunicação"
(`--falhas-sem-com`).

Opções úteis do simulador: `--cenario melhoria` (o gargalo migra do Processamento para a
Inspeção), `--velocidade 10` (tempo 10x mais rápido), `--sem-eventos` (sem emergência, pausa
ou queda de comunicação aleatórias), `--seed 42` (repetível). Veja `python -m simulador -h`.

Com o simulador aberto, dá para provocar situações pelo teclado (útil na demo):

| Comando | Efeito |
|---|---|
| `f 3` | falha na máquina 3 (de novo: repara) |
| `e 3` | emergência liga/desliga |
| `d 3` | desliga/religa |
| `c 3` | derruba/restabelece a comunicação (o coletor leva timeout) |
| `s` | mostra o estado interno |
| `q` | sai |

Esses comandos agem no simulador (no "chão de fábrica"), nunca pelo supervisório.

## Porta de comunicação

O tráfego é Modbus RTU de verdade (mesmo quadro, mesmo CRC) nos três casos; só muda `--porta`:

| Situação | Simulador | Coletor |
|---|---|---|
| Desenvolvimento (padrão) | `socket://127.0.0.1:5020` | `socket://127.0.0.1:5020` |
| Par serial virtual (com0com) | `--porta COM10` | `--porta COM11` |
| Hardware RS485 | (a máquina real) | `--porta COM5` (adaptador USB-RS485) |

O padrão `socket://` leva os quadros RTU sobre TCP local e não precisa de driver. Para testar
numa porta serial de verdade no Windows, instale o [com0com](https://com0com.sourceforge.net/),
que cria um par de portas ligadas entre si (o equivalente ao `socat` do Linux).

## Validar o modelo sem Modbus

```powershell
python -m simulador.modelo --horas 8 --cenario base
python -m unittest -v
```

O primeiro comando imprime o % do tempo em cada estado por máquina. O padrão esperado do
gargalo: ele tem o maior % ativo, as máquinas antes dele ficam bloqueadas e as depois ficam
aguardando peça.

## Estrutura

| Arquivo | O que tem |
|---|---|
| `mapa.py` | mapa de registradores, nomes das máquinas e parâmetros seriais (compartilhado) |
| `simulador/modelo.py` | lógica da linha: ciclos, filas, falhas, emergência, refugo |
| `simulador/__main__.py` | os 5 escravos Modbus RTU e o console de comandos |
| `coletor/modbus.py` | mestre RTU somente leitura (só FC02/FC04), com reconexão |
| `coletor/estados.py` | derivação do estado a partir das entradas discretas |
| `coletor/coleta.py` | uma varredura: lê, deriva o estado, tolera falha isolada, conta peças |
| `coletor/banco.py` | SQLite: esquema, gravação e consultas por período |
| `coletor/gargalo.py` | indicadores por máquina e detecção do gargalo |
| `coletor/__main__.py` | laço do coletor e resumo no terminal |
| `api/app.py` | API HTTP somente leitura (FastAPI) e servidor das páginas |
| `web/` | dashboard: HTML, CSS e JavaScript puro (sem build), fontes locais, `DESIGN.md` |
| `iniciar.py` | sobe simulador + coletor + dashboard |
| `tests/` | testes do modelo, da camada Modbus, dos estados, do banco, do gargalo e da API |

## Banco de dados

`dados/supervisorio.db` (SQLite, modo WAL para a API ler enquanto o coletor grava):

| Tabela | Conteúdo |
|---|---|
| `maquinas` | endereço e nome |
| `intervalos` | estado de cada máquina ao longo do tempo: `(maquina, estado, codigo_falha, inicio, fim)` |
| `producao` | peças e refugo novos por varredura (já descontando reset/estouro do contador) |
| `leitura_atual` | última leitura de cada máquina, para a tela em tempo real |

Guardar intervalos em vez de cada leitura mantém o banco pequeno. O % de tempo num estado é a
soma das durações recortadas ao período (`Banco.tempos_por_estado`). Se o coletor ficar parado,
o buraco não é contado como estado nenhum. Tempos em segundos Unix (UTC).
